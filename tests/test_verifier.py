from app import verifier
from app.domain.models import CommandResult, VerificationReport


def test_legacy_verifier_delegates_to_docker(monkeypatch, tmp_path):
    captured = {}

    class FakeSandbox:
        def verify(self, **kwargs):
            captured.update(kwargs)
            passed = CommandResult(returncode=0, stdout="1 passed")
            return VerificationReport(
                applied=True,
                targeted_tests=passed,
                full_tests=passed,
                lint=passed,
                sandboxed=True,
                network_disabled=True,
                resource_limited=True,
            )

    monkeypatch.setattr(verifier, "DomainDockerSandbox", FakeSandbox)
    result = verifier.apply_patch_and_run_tests(
        "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n",
        str(tmp_path),
    )

    assert result["applied"] is True
    assert result["sandboxed"] is True
    assert captured["repo_path"] == str(tmp_path)
