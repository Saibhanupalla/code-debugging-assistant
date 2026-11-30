import importlib.util
import sys
from pathlib import Path

RUNNER_PATH = Path(__file__).resolve().parents[1] / "sandbox" / "runner.py"
spec = importlib.util.spec_from_file_location("sandbox_runner", RUNNER_PATH)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_ruff_uses_minimal_correctness_rules_without_repo_config(tmp_path):
    argv = runner.ruff_argv(tmp_path)

    assert argv[:4] == [sys.executable, "-m", "ruff", "check"]
    assert "--isolated" in argv
    assert argv[argv.index("--select") + 1] == "E9,F"


def test_ruff_respects_repo_config(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ruff.lint]\nselect = ["E", "F", "SIM"]\n', encoding="utf-8"
    )
    assert "--select" not in runner.ruff_argv(tmp_path)
    assert "--isolated" not in runner.ruff_argv(tmp_path)


def test_ruff_config_detection(tmp_path):
    assert runner.has_ruff_config(tmp_path) is False
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n")
    assert runner.has_ruff_config(tmp_path) is False
    (tmp_path / "ruff.toml").write_text("line-length = 100\n")
    assert runner.has_ruff_config(tmp_path) is True
    (tmp_path / "ruff.toml").unlink()
    (tmp_path / ".ruff.toml").write_text("line-length = 100\n")
    assert runner.has_ruff_config(tmp_path) is True


def test_sandbox_dockerfile_pins_lockfile_tool_versions():
    root = RUNNER_PATH.parents[1]
    dockerfile = (root / "sandbox" / "Dockerfile").read_text()
    lock = (root / "requirements.lock").read_text().splitlines()

    for package in ("ruff", "pytest"):
        pinned = next(line for line in lock if line.startswith(f"{package}=="))
        assert f'"{pinned}"' in dockerfile
