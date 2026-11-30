from app.sandbox.adapter import DomainDockerSandbox
from app.sandbox.models import (
    CommandResult as SandboxCommand,
)
from app.sandbox.models import (
    ReasonCode,
    VerificationResult,
)


def test_domain_adapter_maps_isolation_and_commands():
    result = VerificationResult(
        passed=True,
        reason_code=ReasonCode.SUCCESS,
        message="verified",
        patch_applied=True,
        commands=(
            SandboxCommand(
                name="targeted_pytest",
                argv=("python", "-m", "pytest"),
                returncode=0,
                stdout="1 passed",
            ),
            SandboxCommand(
                name="full_pytest",
                argv=("python", "-m", "pytest"),
                returncode=0,
                stdout="4 passed",
            ),
            SandboxCommand(
                name="ruff",
                argv=("python", "-m", "ruff"),
                returncode=0,
            ),
        ),
    )

    report = DomainDockerSandbox._convert(result)

    assert report.applied is True
    assert report.targeted_tests.passed is True
    assert report.full_tests.stdout == "4 passed"
    assert report.sandboxed is True
    assert report.network_disabled is True
