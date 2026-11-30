"""Container entrypoint for deterministic patch verification."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Correctness-only rules used when the target repository has no Ruff config:
# syntax/IO errors (E9) and pyflakes (F). Style rules are the repo's choice.
DEFAULT_RUFF_RULES = "E9,F"


def run_command(
    name: str, argv: list[str], cwd: Path, timeout_seconds: int
) -> dict[str, Any]:
    started = time.monotonic()
    try:
        completed = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return {
            "name": name,
            "argv": argv,
            "returncode": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "duration_seconds": time.monotonic() - started,
            "timed_out": False,
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "name": name,
            "argv": argv,
            "returncode": None,
            "stdout": _text(exc.stdout),
            "stderr": _text(exc.stderr),
            "duration_seconds": time.monotonic() - started,
            "timed_out": True,
        }
    except OSError as exc:
        return {
            "name": name,
            "argv": argv,
            "returncode": None,
            "stdout": "",
            "stderr": str(exc),
            "duration_seconds": time.monotonic() - started,
            "timed_out": False,
        }


def verify(
    source_repo: Path,
    patch_file: Path,
    targets: list[str],
    command_timeout: int,
    strip: int = 1,
) -> dict[str, Any]:
    workspace = Path("/tmp/workspace")
    try:
        shutil.copytree(source_repo, workspace, symlinks=True)
        local_patch = Path("/tmp/patch.diff")
        shutil.copyfile(patch_file, local_patch)
    except OSError as exc:
        return result(False, "container_error", f"Could not prepare workspace: {exc}")

    commands: list[dict[str, Any]] = []
    apply_argv = ["git", "apply", f"-p{strip}"]
    check = run_command(
        "patch_check",
        [*apply_argv, "--check", str(local_patch)],
        workspace,
        command_timeout,
    )
    commands.append(check)
    if not command_succeeded(check) and not check["timed_out"]:
        # Only hunk header line counts are recomputed; context must still match.
        # Not the default: without diff --git separators, recount reads the next
        # file's "--- " header as a removed line.
        apply_argv = ["git", "apply", "--recount", f"-p{strip}"]
        check = run_command(
            "patch_check_recount",
            [*apply_argv, "--check", str(local_patch)],
            workspace,
            command_timeout,
        )
        commands.append(check)
    if not command_succeeded(check):
        reason = "timeout" if check["timed_out"] else "patch_apply_failed"
        return result(
            False,
            reason,
            "Patch validation timed out"
            if check["timed_out"]
            else "Patch could not be applied",
            commands=commands,
        )

    numstat = run_command(
        "patch_files",
        [*apply_argv, "--numstat", str(local_patch)],
        workspace,
        command_timeout,
    )
    changed_files = [
        line.split("\t", 2)[2]
        for line in numstat["stdout"].splitlines()
        if line.count("\t") >= 2
    ]

    apply = run_command(
        "patch_apply",
        [*apply_argv, str(local_patch)],
        workspace,
        command_timeout,
    )
    commands.append(apply)
    if not command_succeeded(apply):
        reason = "timeout" if apply["timed_out"] else "patch_apply_failed"
        return result(
            False,
            reason,
            "Patch application timed out"
            if apply["timed_out"]
            else "Patch could not be applied",
            commands=commands,
        )

    if targets:
        targeted = run_command(
            "targeted_pytest",
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *targets],
            workspace,
            command_timeout,
        )
        commands.append(targeted)
        if not command_succeeded(targeted):
            reason = "timeout" if targeted["timed_out"] else "targeted_tests_failed"
            return result(
                False,
                reason,
                "Targeted pytest timed out"
                if targeted["timed_out"]
                else "Targeted pytest failed",
                patch_applied=True,
                commands=commands,
            )

    full = run_command(
        "full_pytest",
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        workspace,
        command_timeout,
    )
    commands.append(full)
    if not command_succeeded(full):
        reason = "timeout" if full["timed_out"] else "full_tests_failed"
        return result(
            False,
            reason,
            "Full pytest timed out" if full["timed_out"] else "Full pytest failed",
            patch_applied=True,
            commands=commands,
        )

    lint = run_command("ruff", ruff_argv(workspace), workspace, command_timeout)
    commands.append(lint)
    if not command_succeeded(lint):
        reason = "timeout" if lint["timed_out"] else "ruff_failed"
        return result(
            False,
            reason,
            "Ruff timed out" if lint["timed_out"] else "Ruff failed",
            patch_applied=True,
            commands=commands,
        )

    outcome = result(
        True,
        "success",
        "Patch passed targeted pytest, full pytest, and ruff",
        patch_applied=True,
        commands=commands,
    )
    outcome["applied_patch"] = canonical_patch(
        source_repo, workspace, changed_files, command_timeout
    )
    return outcome


def ruff_argv(workspace: Path) -> list[str]:
    base = [sys.executable, "-m", "ruff", "check", ".", "--no-cache"]
    if has_ruff_config(workspace):
        return base
    return [*base, "--isolated", "--select", DEFAULT_RUFF_RULES]


def has_ruff_config(repo: Path) -> bool:
    if (repo / "ruff.toml").is_file() or (repo / ".ruff.toml").is_file():
        return True
    pyproject = repo / "pyproject.toml"
    try:
        return "[tool.ruff" in pyproject.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False


def canonical_patch(
    source_repo: Path, workspace: Path, files: list[str], timeout_seconds: int
) -> str:
    """Re-diff the applied result so the emitted patch applies with plain git."""

    scratch = Path("/tmp/canonical")
    chunks: list[str] = []
    for rel in files:
        before = scratch / "a" / rel
        after = scratch / "b" / rel
        before.parent.mkdir(parents=True, exist_ok=True)
        after.parent.mkdir(parents=True, exist_ok=True)
        original = source_repo / rel
        if original.is_file():
            shutil.copyfile(original, before)
            left = f"a/{rel}"
        else:
            left = "/dev/null"
        shutil.copyfile(workspace / rel, after)
        diff = run_command(
            "canonical_diff",
            [
                "git",
                "diff",
                "--no-index",
                "--no-prefix",
                "--no-color",
                "--no-ext-diff",
                left,
                f"b/{rel}",
            ],
            scratch,
            timeout_seconds,
        )
        if diff["timed_out"] or diff["returncode"] not in (0, 1):
            return ""
        chunks.append(diff["stdout"])
    return "".join(chunks)


def command_succeeded(command: dict[str, Any]) -> bool:
    return not command["timed_out"] and command["returncode"] == 0


def result(
    passed: bool,
    reason_code: str,
    message: str,
    *,
    patch_applied: bool = False,
    commands: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "passed": passed,
        "reason_code": reason_code,
        "message": message,
        "patch_applied": patch_applied,
        "commands": commands or [],
    }


def _text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode(errors="replace") if isinstance(value, bytes) else value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--patch", type=Path, required=True)
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--command-timeout", type=int, default=180)
    parser.add_argument("--strip", type=int, choices=(0, 1), default=1)
    args = parser.parse_args()
    outcome = verify(
        args.repo, args.patch, args.target, args.command_timeout, args.strip
    )
    print(json.dumps(outcome, separators=(",", ":")))


if __name__ == "__main__":
    main()
