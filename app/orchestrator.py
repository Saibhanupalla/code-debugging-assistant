"""Compatibility facade over the typed Verified Repair Clerk service."""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.bootstrap import build_repair_service
from app.domain.models import RepairRequest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_REPO_PATH = os.getenv("PROJECT_REPO_PATH", str(PROJECT_ROOT / "demo_repo"))


def strip_fences(text: str) -> str:
    """Retained for callers migrating from the Phase 0 JSON pipeline."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 1)[1]
        text = text.rsplit("```", 1)[0]
        if text.lstrip().startswith("json"):
            text = text.lstrip()[4:]
    return text.strip()


def validate_json(text: str):
    """Validate the legacy generated-candidate shape."""
    try:
        data = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return False, "invalid_json"
    if not isinstance(data, dict):
        return False, "not_object"
    required = [
        "answer",
        "claims",
        "patch",
        "explanation",
        "related_files",
        "cross_file_reasoning",
        "confidence",
    ]
    for key in required:
        if key not in data:
            return False, f"missing_field_{key}"
    return True, data


def validate_claim_evidence(data: dict, valid_ids: set[str]):
    """Legacy citation helper; the new engine uses the confidence gate."""
    invalid_claims = []
    for index, claim in enumerate(data.get("claims", [])):
        evidence_ids = claim.get("evidence_ids", [])
        unknown_ids = sorted(set(evidence_ids) - valid_ids)
        if not evidence_ids or unknown_ids:
            invalid_claims.append(
                {
                    "claim_index": index,
                    "unknown_ids": unknown_ids,
                    "reason": "missing_evidence"
                    if not evidence_ids
                    else "unknown_evidence",
                }
            )
    return invalid_claims


def propose_fix(user_query: str, namespace: str | None = None):
    """Run the new typed service synchronously for legacy API clients."""
    request = RepairRequest(
        repo_path=PROJECT_REPO_PATH,
        bug_report=user_query,
        namespace=namespace,
    )
    service = build_repair_service(request.repo_path)
    return service.run(request).model_dump(mode="json")
