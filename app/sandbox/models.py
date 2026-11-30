"""Result models owned by the sandbox boundary."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class ReasonCode(str, Enum):
    """Stable machine-readable verification outcomes."""

    SUCCESS = "success"
    DOCKER_UNAVAILABLE = "docker_unavailable"
    IMAGE_BUILD_FAILED = "image_build_failed"
    INVALID_REPOSITORY = "invalid_repository"
    PATCH_TOO_LARGE = "patch_too_large"
    PATCH_INVALID = "patch_invalid"
    PATCH_PATH_FORBIDDEN = "patch_path_forbidden"
    PATCH_APPLY_FAILED = "patch_apply_failed"
    TARGETED_TESTS_FAILED = "targeted_tests_failed"
    FULL_TESTS_FAILED = "full_tests_failed"
    RUFF_FAILED = "ruff_failed"
    TIMEOUT = "timeout"
    CONTAINER_ERROR = "container_error"
    MALFORMED_RESULT = "malformed_result"


@dataclass(frozen=True)
class CommandResult:
    """Captured result for one command run in the sandbox."""

    name: str
    argv: tuple[str, ...]
    returncode: int | None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    timed_out: bool = False

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> CommandResult:
        return cls(
            name=str(value["name"]),
            argv=tuple(str(item) for item in value.get("argv", ())),
            returncode=value.get("returncode"),
            stdout=str(value.get("stdout", "")),
            stderr=str(value.get("stderr", "")),
            duration_seconds=float(value.get("duration_seconds", 0.0)),
            timed_out=bool(value.get("timed_out", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["argv"] = list(self.argv)
        return result


@dataclass(frozen=True)
class VerificationResult:
    """The fail-closed outcome of applying and checking a patch."""

    passed: bool
    reason_code: ReasonCode
    message: str
    patch_applied: bool = False
    commands: tuple[CommandResult, ...] = field(default_factory=tuple)
    applied_patch: str = ""

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> VerificationResult:
        return cls(
            passed=bool(value.get("passed", False)),
            reason_code=ReasonCode(value["reason_code"]),
            message=str(value.get("message", "")),
            patch_applied=bool(value.get("patch_applied", False)),
            commands=tuple(
                CommandResult.from_dict(item) for item in value.get("commands", ())
            ),
            applied_patch=str(value.get("applied_patch", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reason_code": self.reason_code.value,
            "message": self.message,
            "patch_applied": self.patch_applied,
            "commands": [command.to_dict() for command in self.commands],
            "applied_patch": self.applied_patch,
        }
