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
) -> dict[str, Any]:
    workspace = Path("/tmp/workspace")
    try:
        shutil.copytree(source_repo, workspace, symlinks=True)
        local_patch = Path("/tmp/patch.diff")
        shutil.copyfile(patch_file, local_patch)
    except OSError as exc:
        return result(False, "container_error", f"Could not prepare workspace: {exc}")

    commands: list[dict[str, Any]] = []
    check = run_command(
        "patch_check",
        ["git", "apply", "--check", str(local_patch)],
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

    apply = run_command(
        "patch_apply",
        ["git", "apply", str(local_patch)],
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

    lint = run_command(
        "ruff",
        [sys.executable, "-m", "ruff", "check", ".", "--no-cache"],
        workspace,
        command_timeout,
    )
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

    return result(
        True,
        "success",
        "Patch passed targeted pytest, full pytest, and ruff",
        patch_applied=True,
        commands=commands,
    )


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
    args = parser.parse_args()
    outcome = verify(args.repo, args.patch, args.target, args.command_timeout)
    print(json.dumps(outcome, separators=(",", ":")))


if __name__ == "__main__":
    main()
