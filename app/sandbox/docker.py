"""Fail-closed OCI sandbox. Local macOS runs use OrbStack's Docker API."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Sequence

from app.sandbox.models import ReasonCode, VerificationResult
from app.sandbox.runtime import container_cli, engine_unavailable_message

_DEPENDENCY_FILES = {
    "package-lock.json",
    "package.json",
    "pipfile",
    "pipfile.lock",
    "poetry.lock",
    "pyproject.toml",
    "setup.cfg",
    "setup.py",
    "uv.lock",
    "yarn.lock",
}


class PatchValidationError(ValueError):
    """Raised when a patch is unsafe to expose to the sandbox."""

    def __init__(self, reason_code: ReasonCode, message: str) -> None:
        super().__init__(message)
        self.reason_code = reason_code


class DockerSandbox:
    """Verify patches in a resource-limited, networkless container."""

    def __init__(
        self,
        *,
        image: str = "verified-repair-clerk-sandbox:latest",
        timeout_seconds: int = 300,
        command_timeout_seconds: int = 180,
        cpus: float = 1.0,
        memory: str = "512m",
        pids_limit: int = 128,
        tmpfs_size: str = "512m",
        max_patch_bytes: int = 256_000,
        max_changed_files: int = 2,
        max_changed_lines: int = 80,
        auto_build: bool = True,
        project_root: str | Path | None = None,
        docker_command: list[str] | None = None,
    ) -> None:
        self.image = image
        self.timeout_seconds = timeout_seconds
        self.command_timeout_seconds = command_timeout_seconds
        self.cpus = cpus
        self.memory = memory
        self.pids_limit = pids_limit
        self.tmpfs_size = tmpfs_size
        self.max_patch_bytes = max_patch_bytes
        self.max_changed_files = max_changed_files
        self.max_changed_lines = max_changed_lines
        self.auto_build = auto_build
        self.docker_command = list(docker_command or container_cli())
        self.project_root = (
            Path(project_root).resolve()
            if project_root is not None
            else Path(__file__).resolve().parents[2]
        )

    def _cli(self, *args: str) -> list[str]:
        return [*self.docker_command, *args]

    def verify(
        self,
        repo_path: str | Path,
        patch: str,
        targeted_tests: Sequence[str] = (),
    ) -> VerificationResult:
        """Copy a repository, validate its patch, and run all verification gates."""

        if patch and not patch.endswith("\n"):
            patch += "\n"
        try:
            strip = self._validate_patch(patch)
            targets = self._validate_targets(targeted_tests)
        except PatchValidationError as exc:
            return self._failure(exc.reason_code, str(exc))

        repo = Path(repo_path).expanduser().resolve()
        if not repo.is_dir():
            return self._failure(
                ReasonCode.INVALID_REPOSITORY,
                f"Repository directory does not exist: {repo}",
            )

        docker_error = self._prepare_image()
        if docker_error is not None:
            return docker_error

        with tempfile.TemporaryDirectory(prefix="docker_sandbox_") as temp_dir:
            input_dir = Path(temp_dir)
            copied_repo = input_dir / "repo"
            patch_file = input_dir / "patch.diff"
            try:
                shutil.copytree(
                    repo,
                    copied_repo,
                    symlinks=True,
                    ignore=shutil.ignore_patterns(
                        ".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"
                    ),
                )
                patch_file.write_text(patch, encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                return self._failure(
                    ReasonCode.INVALID_REPOSITORY,
                    f"Could not copy repository: {exc}",
                )

            return self._run_container(copied_repo, patch_file, targets, strip)

    def _prepare_image(self) -> VerificationResult | None:
        try:
            available = subprocess.run(
                self._cli("version", "--format", "{{.Server.Version}}"),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as exc:
            return self._failure(
                ReasonCode.DOCKER_UNAVAILABLE, engine_unavailable_message(exc)
            )
        if available.returncode != 0:
            detail = available.stderr.strip() or available.stdout.strip()
            return self._failure(
                ReasonCode.DOCKER_UNAVAILABLE,
                engine_unavailable_message(detail or "engine not running"),
            )

        try:
            inspected = subprocess.run(
                self._cli("image", "inspect", self.image),
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return self._failure(
                ReasonCode.DOCKER_UNAVAILABLE, engine_unavailable_message(exc)
            )
        if inspected.returncode == 0:
            return None
        if not self.auto_build:
            return self._failure(
                ReasonCode.IMAGE_BUILD_FAILED,
                f"Sandbox image is not available: {self.image}",
            )

        dockerfile = self.project_root / "sandbox" / "Dockerfile"
        if not dockerfile.is_file():
            return self._failure(
                ReasonCode.IMAGE_BUILD_FAILED,
                f"Sandbox Dockerfile is missing: {dockerfile}",
            )
        try:
            built = subprocess.run(
                self._cli(
                    "build",
                    "--file",
                    str(dockerfile),
                    "--tag",
                    self.image,
                    str(self.project_root),
                ),
                capture_output=True,
                text=True,
                timeout=max(self.timeout_seconds, 300),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return self._failure(
                ReasonCode.IMAGE_BUILD_FAILED,
                f"Could not build sandbox image: {exc}",
            )
        if built.returncode != 0:
            detail = built.stderr.strip() or built.stdout.strip()
            return self._failure(
                ReasonCode.IMAGE_BUILD_FAILED,
                f"Sandbox image build failed: {detail}",
            )
        return None

    def _run_container(
        self,
        copied_repo: Path,
        patch_file: Path,
        targeted_tests: tuple[str, ...],
        strip: int = 1,
    ) -> VerificationResult:
        container_name = f"cda-sandbox-{uuid.uuid4().hex[:12]}"
        command = [
            *self.docker_command,
            "run",
            "--rm",
            "--name",
            container_name,
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            f"/tmp:rw,nosuid,nodev,size={self.tmpfs_size}",
            "--cpus",
            str(self.cpus),
            "--memory",
            self.memory,
            "--pids-limit",
            str(self.pids_limit),
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "65532:65532",
            "--env",
            "HOME=/tmp",
            "--volume",
            f"{copied_repo}:/input/repo:ro",
            "--volume",
            f"{patch_file}:/input/patch.diff:ro",
            self.image,
            "python",
            "/opt/sandbox/runner.py",
            "--repo",
            "/input/repo",
            "--patch",
            "/input/patch.diff",
            "--command-timeout",
            str(self.command_timeout_seconds),
            "--strip",
            str(strip),
        ]
        for target in targeted_tests:
            command.extend(["--target", target])

        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self._remove_container(container_name)
            return self._failure(
                ReasonCode.TIMEOUT,
                f"Sandbox exceeded {self.timeout_seconds} seconds",
            )
        except OSError as exc:
            return self._failure(
                ReasonCode.DOCKER_UNAVAILABLE,
                engine_unavailable_message(exc),
            )

        if completed.returncode != 0:
            detail = completed.stderr.strip() or completed.stdout.strip()
            return self._failure(
                ReasonCode.CONTAINER_ERROR,
                f"Sandbox container failed: {detail}",
            )

        try:
            payload = json.loads(completed.stdout)
            return VerificationResult.from_dict(payload)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            return self._failure(
                ReasonCode.MALFORMED_RESULT,
                f"Sandbox returned an invalid result: {exc}",
            )

    def _remove_container(self, container_name: str) -> None:
        try:
            subprocess.run(
                self._cli("rm", "--force", container_name),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass

    def _validate_patch(self, patch: str) -> int:
        """Validate the patch and return the ``git apply -p`` strip level."""

        if not patch.strip():
            raise PatchValidationError(ReasonCode.PATCH_INVALID, "Patch is empty")
        try:
            patch_size = len(patch.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise PatchValidationError(
                ReasonCode.PATCH_INVALID, f"Patch is not valid UTF-8: {exc}"
            ) from exc
        if patch_size > self.max_patch_bytes:
            raise PatchValidationError(
                ReasonCode.PATCH_TOO_LARGE,
                f"Patch is {patch_size} bytes; limit is {self.max_patch_bytes}",
            )
        if "\x00" in patch or "GIT binary patch" in patch:
            raise PatchValidationError(
                ReasonCode.PATCH_INVALID, "Binary patches are not accepted"
            )

        raw_paths: list[str] = []
        renamed: set[str] = set()
        has_hunk = False
        changed_lines = 0
        for line in patch.splitlines():
            if line.startswith("@@ "):
                has_hunk = True
            elif line.startswith("diff --git "):
                try:
                    parts = shlex.split(line)
                except ValueError as exc:
                    raise PatchValidationError(
                        ReasonCode.PATCH_INVALID, f"Malformed diff header: {exc}"
                    ) from exc
                if len(parts) != 4:
                    raise PatchValidationError(
                        ReasonCode.PATCH_INVALID, "Malformed diff --git header"
                    )
                raw_paths.extend((parts[2], parts[3]))
            elif line.startswith(("--- ", "+++ ")):
                raw_path = line[4:].split("\t", 1)[0]
                if raw_path != "/dev/null":
                    raw_paths.append(self._unquote_path(raw_path))
            elif line.startswith(
                ("rename from ", "rename to ", "copy from ", "copy to ")
            ):
                renamed.add(line.split(" ", 2)[2])
            elif line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
                changed_lines += 1

        prefixed = {path.startswith(("a/", "b/")) for path in raw_paths}
        if len(prefixed) > 1:
            raise PatchValidationError(
                ReasonCode.PATCH_INVALID,
                "Patch mixes a/ b/ prefixed and unprefixed paths",
            )
        strip = 1 if prefixed == {True} else 0
        paths = {path[2:] if strip else path for path in raw_paths} | renamed
        paths.discard("")
        if not paths or not has_hunk:
            raise PatchValidationError(
                ReasonCode.PATCH_INVALID,
                "Patch must contain a unified diff with at least one hunk",
            )
        if len(paths) > self.max_changed_files:
            raise PatchValidationError(
                ReasonCode.PATCH_TOO_LARGE,
                f"Patch changes {len(paths)} files; limit is {self.max_changed_files}",
            )
        if changed_lines > self.max_changed_lines:
            raise PatchValidationError(
                ReasonCode.PATCH_TOO_LARGE,
                f"Patch changes {changed_lines} lines; limit is {self.max_changed_lines}",
            )
        for path in paths:
            self._validate_changed_path(path)
        return strip

    @staticmethod
    def _unquote_path(path: str) -> str:
        if not path.startswith('"'):
            return path
        try:
            values = shlex.split(path)
        except ValueError as exc:
            raise PatchValidationError(
                ReasonCode.PATCH_INVALID, f"Malformed quoted path: {exc}"
            ) from exc
        if len(values) != 1:
            raise PatchValidationError(
                ReasonCode.PATCH_INVALID, "Malformed quoted patch path"
            )
        return values[0]

    @staticmethod
    def _validate_changed_path(path: str) -> None:
        if "\\" in path:
            raise PatchValidationError(
                ReasonCode.PATCH_PATH_FORBIDDEN,
                f"Backslashes are forbidden in patch path: {path}",
            )
        pure_path = PurePosixPath(path)
        if pure_path.is_absolute() or ".." in pure_path.parts or not pure_path.parts:
            raise PatchValidationError(
                ReasonCode.PATCH_PATH_FORBIDDEN,
                f"Unsafe patch path: {path}",
            )
        lowered_parts = tuple(part.lower() for part in pure_path.parts)
        name = lowered_parts[-1]
        if (
            "tests" in lowered_parts
            or name.startswith("test_")
            or name.endswith("_test.py")
        ):
            raise PatchValidationError(
                ReasonCode.PATCH_PATH_FORBIDDEN,
                f"Patch may not modify tests: {path}",
            )
        if (
            name in _DEPENDENCY_FILES
            or name.startswith("requirements")
            or name.endswith((".lock", ".toml"))
        ):
            raise PatchValidationError(
                ReasonCode.PATCH_PATH_FORBIDDEN,
                f"Patch may not modify dependency metadata: {path}",
            )

    @staticmethod
    def _validate_targets(targeted_tests: Sequence[str]) -> tuple[str, ...]:
        validated: list[str] = []
        for target in targeted_tests:
            value = str(target)
            path_part = value.split("::", 1)[0]
            pure_path = PurePosixPath(path_part)
            if (
                not value
                or value.startswith("-")
                or "\x00" in value
                or "\\" in value
                or pure_path.is_absolute()
                or ".." in pure_path.parts
            ):
                raise PatchValidationError(
                    ReasonCode.PATCH_PATH_FORBIDDEN,
                    f"Unsafe targeted test: {value}",
                )
            validated.append(value)
        return tuple(validated)

    @staticmethod
    def _failure(reason_code: ReasonCode, message: str) -> VerificationResult:
        return VerificationResult(
            passed=False,
            reason_code=reason_code,
            message=message,
        )
