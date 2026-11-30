"""Compatibility verification helpers.

Patch execution now fails closed through OrbStack. Host subprocess helpers remain
only for diagnostics and trusted development commands.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.sandbox.adapter import DomainDockerSandbox


def run_linter_on_file(repo_root: str, file_path: str):
    try:
        root = Path(repo_root).resolve()
        path = Path(file_path)
        relative = (
            str(path.resolve().relative_to(root)) if path.is_absolute() else str(path)
        )
    except (OSError, ValueError):
        relative = str(file_path)
    return _run(
        [sys.executable, "-m", "ruff", "check", relative, "--output-format", "json"],
        repo_root,
        30,
    )


def run_pytest(repo_root: str, test_pattern: str | None = None):
    command = [sys.executable, "-m", "pytest", "-q"]
    if test_pattern:
        command += ["-k", test_pattern]
    return _run(command, repo_root, 120)


def apply_patch_and_run_tests(patch_text: str, repo_path: str):
    """Legacy facade; never applies or executes a patch on the host."""
    report = DomainDockerSandbox().verify(
        repo_path=repo_path,
        patch=patch_text,
    )
    return report.model_dump(mode="json")


def _run(command: list[str], cwd: str, timeout: int):
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": str(exc)}
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }
