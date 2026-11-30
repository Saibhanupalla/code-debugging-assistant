from __future__ import annotations

from collections.abc import Sequence

from app.domain.models import CommandResult, VerificationReport
from app.sandbox.docker import DockerSandbox
from app.sandbox.models import VerificationResult


class DomainDockerSandbox:
    """Translate the OrbStack-backed sandbox result into the repair domain."""

    def __init__(self, sandbox: DockerSandbox | None = None):
        self.sandbox = sandbox or DockerSandbox(
            image="verified-repair-clerk-sandbox:latest"
        )

    def verify(
        self,
        *,
        repo_path: str,
        patch: str,
        targeted_tests: Sequence[str] = (),
    ) -> VerificationReport:
        result = self.sandbox.verify(repo_path, patch, targeted_tests)
        return self._convert(result)

    @staticmethod
    def _convert(result: VerificationResult) -> VerificationReport:
        commands = {command.name: command for command in result.commands}

        def convert(name: str) -> CommandResult | None:
            command = commands.get(name)
            if not command:
                return None
            return CommandResult(
                command=list(command.argv),
                returncode=command.returncode,
                stdout=command.stdout,
                stderr=command.stderr,
                duration_ms=int(command.duration_seconds * 1000),
                timed_out=command.timed_out,
            )

        full_tests = convert("full_pytest")
        targeted = convert("targeted_pytest") or full_tests
        docker_executed = bool(result.commands)
        return VerificationReport(
            applied=result.patch_applied,
            reason_code=result.reason_code.value,
            targeted_tests=targeted,
            full_tests=full_tests,
            lint=convert("ruff"),
            sandboxed=docker_executed,
            network_disabled=docker_executed,
            resource_limited=docker_executed,
            applied_patch=result.applied_patch or None,
        )
