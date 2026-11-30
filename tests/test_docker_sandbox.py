import json
import subprocess
from pathlib import Path
from unittest.mock import call, patch

import pytest

from app.sandbox import DockerSandbox, ReasonCode

SOURCE_PATCH = """--- a/calculator.py
+++ b/calculator.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a - b
+    return a + b
"""


def completed(
    argv: list[str], returncode: int = 0, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(argv, returncode, stdout, stderr)


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calculator.py").write_text(
        "def add(a, b):\n    return a - b\n", encoding="utf-8"
    )
    return repo


def test_fails_closed_when_docker_is_unavailable(tmp_path):
    repo = make_repo(tmp_path)
    sandbox = DockerSandbox(docker_command=["docker"])

    with patch(
        "app.sandbox.docker.subprocess.run", side_effect=FileNotFoundError("docker")
    ):
        outcome = sandbox.verify(repo, SOURCE_PATCH)

    assert outcome.passed is False
    assert outcome.reason_code is ReasonCode.DOCKER_UNAVAILABLE
    assert outcome.patch_applied is False


@pytest.mark.parametrize(
    ("path", "expected_message"),
    [
        ("../secrets.py", "Unsafe patch path"),
        ("tests/test_calculator.py", "may not modify tests"),
        ("requirements.txt", "dependency metadata"),
    ],
)
def test_rejects_forbidden_patch_paths_without_starting_docker(
    tmp_path, path, expected_message
):
    repo = make_repo(tmp_path)
    unsafe_patch = f"""--- a/{path}
+++ b/{path}
@@ -1 +1 @@
-old
+new
"""

    with patch("app.sandbox.docker.subprocess.run") as run:
        outcome = DockerSandbox(docker_command=["docker"]).verify(repo, unsafe_patch)

    assert outcome.reason_code is ReasonCode.PATCH_PATH_FORBIDDEN
    assert expected_message in outcome.message
    run.assert_not_called()


def test_rejects_oversized_patch_without_starting_docker(tmp_path):
    repo = make_repo(tmp_path)
    sandbox = DockerSandbox(max_patch_bytes=16, docker_command=["docker"])

    with patch("app.sandbox.docker.subprocess.run") as run:
        outcome = sandbox.verify(repo, SOURCE_PATCH)

    assert outcome.reason_code is ReasonCode.PATCH_TOO_LARGE
    run.assert_not_called()


def test_runs_container_with_isolation_and_resource_limits(tmp_path):
    repo = make_repo(tmp_path)
    payload = {
        "passed": True,
        "reason_code": "success",
        "message": "verified",
        "patch_applied": True,
        "commands": [
            {
                "name": "full_pytest",
                "argv": ["python", "-m", "pytest", "-q"],
                "returncode": 0,
                "stdout": "1 passed",
                "stderr": "",
                "duration_seconds": 0.1,
                "timed_out": False,
            }
        ],
    }
    responses = [
        completed(["docker", "version"], stdout="27.0.0"),
        completed(["docker", "image", "inspect"]),
        completed(["docker", "run"], stdout=json.dumps(payload)),
    ]

    with patch("app.sandbox.docker.subprocess.run", side_effect=responses) as run:
        outcome = DockerSandbox(auto_build=False, docker_command=["docker"]).verify(
            repo, SOURCE_PATCH, ["tests/test_calculator.py::test_add"]
        )

    assert outcome.passed is True
    assert outcome.reason_code is ReasonCode.SUCCESS
    assert outcome.commands[0].stdout == "1 passed"
    docker_run = run.call_args_list[2].args[0]
    assert docker_run[:2] == ["docker", "run"]
    assert _option(docker_run, "--network") == "none"
    assert "--read-only" in docker_run
    assert _option(docker_run, "--cpus") == "1.0"
    assert _option(docker_run, "--memory") == "512m"
    assert _option(docker_run, "--pids-limit") == "128"
    assert _option(docker_run, "--cap-drop") == "ALL"
    assert _option(docker_run, "--security-opt") == "no-new-privileges"
    assert _option(docker_run, "--tmpfs").startswith("/tmp:rw,nosuid,nodev,size=")
    assert docker_run.count("--volume") == 2
    assert "tests/test_calculator.py::test_add" in docker_run


def test_container_timeout_is_fail_closed_and_forcibly_removed(tmp_path):
    repo = make_repo(tmp_path)
    responses = [
        completed(["docker", "version"], stdout="27.0.0"),
        completed(["docker", "image", "inspect"]),
        subprocess.TimeoutExpired(["docker", "run"], timeout=1),
        completed(["docker", "rm"]),
    ]

    with patch("app.sandbox.docker.subprocess.run", side_effect=responses) as run:
        outcome = DockerSandbox(
            timeout_seconds=1, auto_build=False, docker_command=["docker"]
        ).verify(repo, SOURCE_PATCH)

    assert outcome.reason_code is ReasonCode.TIMEOUT
    remove_call = run.call_args_list[3]
    assert remove_call.args[0][:3] == ["docker", "rm", "--force"]


def test_missing_image_is_built_from_sandbox_dockerfile(tmp_path):
    repo = make_repo(tmp_path)
    dockerfile = tmp_path / "sandbox" / "Dockerfile"
    dockerfile.parent.mkdir()
    dockerfile.write_text("FROM scratch\n", encoding="utf-8")
    payload = {
        "passed": False,
        "reason_code": "full_tests_failed",
        "message": "Full pytest failed",
        "patch_applied": True,
        "commands": [],
    }
    responses = [
        completed(["docker", "version"], stdout="27.0.0"),
        completed(["docker", "image", "inspect"], returncode=1),
        completed(["docker", "build"]),
        completed(["docker", "run"], stdout=json.dumps(payload)),
    ]

    with patch("app.sandbox.docker.subprocess.run", side_effect=responses) as run:
        outcome = DockerSandbox(
            project_root=tmp_path, docker_command=["docker"]
        ).verify(repo, SOURCE_PATCH)

    assert outcome.reason_code is ReasonCode.FULL_TESTS_FAILED
    assert run.call_args_list[2] == call(
        [
            "docker",
            "build",
            "--file",
            str(dockerfile),
            "--tag",
            "verified-repair-clerk-sandbox:latest",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def _option(command: list[str], name: str) -> str:
    return command[command.index(name) + 1]


def docker_available() -> bool:
    from app.sandbox.runtime import container_cli

    try:
        check = subprocess.run(
            [*container_cli(), "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return False
    return check.returncode == 0


@pytest.mark.skipif(
    not docker_available(), reason="OrbStack/Docker engine is unavailable"
)
def test_docker_sandbox_integration(tmp_path):
    repo = make_repo(tmp_path)
    tests = repo / "tests"
    tests.mkdir()
    (tests / "test_calculator.py").write_text(
        "from calculator import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    outcome = DockerSandbox(
        image="code-debug-assistant-sandbox:test",
        timeout_seconds=300,
    ).verify(repo, SOURCE_PATCH, ["tests/test_calculator.py"])

    assert outcome.passed is True, outcome.to_dict()
    assert [command.name for command in outcome.commands] == [
        "patch_check",
        "patch_apply",
        "targeted_pytest",
        "full_pytest",
        "ruff",
    ]
