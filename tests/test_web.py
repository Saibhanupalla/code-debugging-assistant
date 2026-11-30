from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import _parse_test_command, app


def test_home_and_health_render():
    client = TestClient(app)

    home = client.get("/")
    health = client.get("/health")
    benchmark = client.get("/benchmark")

    assert home.status_code == 200
    assert "Verified Repair Clerk" in home.text
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert benchmark.status_code == 200
    assert "Reproducible evaluation" in benchmark.text


def test_test_command_allowlist():
    assert _parse_test_command("python -m pytest -q tests") == [
        "python",
        "-m",
        "pytest",
        "-q",
        "tests",
    ]

    try:
        _parse_test_command("python -c 'print(1)'")
    except HTTPException as exc:
        assert exc.status_code == 422
    else:
        raise AssertionError("non-pytest command should be rejected")
