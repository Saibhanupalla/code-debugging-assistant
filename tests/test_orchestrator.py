import json
from types import SimpleNamespace

from app import orchestrator


def test_strip_fences_does_not_decode_json_escapes():
    raw = '```json\n{"message":"line one\\nline two","symbol":"\\u2603"}\n```'

    clean = orchestrator.strip_fences(raw)

    assert "\\n" in clean
    assert "\\u2603" in clean
    assert json.loads(clean)["symbol"] == "☃"


def test_validate_json_rejects_invalid_and_incomplete_responses():
    assert orchestrator.validate_json("{") == (False, "invalid_json")
    assert orchestrator.validate_json("{}") == (False, "missing_field_answer")


def test_validate_claim_evidence_rejects_missing_and_unknown_ids():
    data = {
        "claims": [
            {"text": "missing", "evidence_ids": []},
            {"text": "unknown", "evidence_ids": ["unknown-id"]},
            {"text": "valid", "evidence_ids": ["known-id"]},
        ]
    }

    invalid = orchestrator.validate_claim_evidence(data, {"known-id"})

    assert invalid == [
        {
            "claim_index": 0,
            "unknown_ids": [],
            "reason": "missing_evidence",
        },
        {
            "claim_index": 1,
            "unknown_ids": ["unknown-id"],
            "reason": "unknown_evidence",
        },
    ]


def test_propose_fix_delegates_to_typed_service(monkeypatch, tmp_path):
    captured = {}

    class FakeService:
        def run(self, request):
            captured["request"] = request
            return SimpleNamespace(
                model_dump=lambda **kwargs: {
                    "status": "completed",
                    "bug_report": request.bug_report,
                }
            )

    monkeypatch.setattr(orchestrator, "PROJECT_REPO_PATH", str(tmp_path))
    monkeypatch.setattr(
        orchestrator, "build_repair_service", lambda path: FakeService()
    )

    result = orchestrator.propose_fix("fix the empty input crash")

    assert result == {
        "status": "completed",
        "bug_report": "fix the empty input crash",
    }
    assert captured["request"].repo_path == str(tmp_path.resolve())
