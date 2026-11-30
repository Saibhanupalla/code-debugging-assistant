"""Structural interface for patch verification sandboxes."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, Sequence

from app.sandbox.models import VerificationResult


class Sandbox(Protocol):
    """A backend that verifies a patch against an isolated repository copy."""

    def verify(
        self,
        repo_path: str | Path,
        patch: str,
        targeted_tests: Sequence[str] = (),
    ) -> VerificationResult:
        """Apply ``patch`` and run the configured verification gates."""
