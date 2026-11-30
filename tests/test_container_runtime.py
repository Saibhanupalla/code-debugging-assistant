import sys

from app.sandbox.runtime import (
    container_cli,
    engine_unavailable_message,
    orbstack_present,
)


def test_mac_defaults_to_orbstack_context(monkeypatch):
    monkeypatch.delenv("SANDBOX_DOCKER_CONTEXT", raising=False)
    monkeypatch.delenv("SANDBOX_DOCKER_BIN", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")

    assert container_cli() == ["docker", "--context", "orbstack"]


def test_linux_without_orbstack_uses_default_docker(monkeypatch):
    monkeypatch.delenv("SANDBOX_DOCKER_CONTEXT", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr("app.sandbox.runtime.orbstack_present", lambda: False)

    assert container_cli() == ["docker"]


def test_explicit_context_override(monkeypatch):
    monkeypatch.setenv("SANDBOX_DOCKER_CONTEXT", "default")
    monkeypatch.setenv("SANDBOX_DOCKER_BIN", "docker")

    assert container_cli() == ["docker"]

    monkeypatch.setenv("SANDBOX_DOCKER_CONTEXT", "orbstack")
    assert container_cli() == ["docker", "--context", "orbstack"]


def test_orbstack_error_tells_the_operator_to_start_it(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    message = engine_unavailable_message("connection refused")

    assert "OrbStack" in message
    assert "orbstack.dev" in message
    assert "Docker Desktop is not used" in message


def test_orbstack_present_detects_home_directory(tmp_path, monkeypatch):
    monkeypatch.setattr("app.sandbox.runtime.Path.home", lambda: tmp_path)
    (tmp_path / ".orbstack").mkdir()
    monkeypatch.setattr("app.sandbox.runtime.shutil.which", lambda name: None)

    assert orbstack_present() is True
