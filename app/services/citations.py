"""Map the citation strings a model emits back to evidence it was actually shown.

Each prompt labels its evidence blocks with short aliases (E1..En). Resolution
only ever returns the full ID of an item in ``evidence``; anything ambiguous or
not shown is left untouched so the gate rejects it as ``unknown_evidence_id``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.domain.models import Claim, EvidenceItem, RepairCandidate

_ALIAS = re.compile(r"E([1-9][0-9]*)", re.IGNORECASE)
_HASH = re.compile(r"[0-9a-f]{64}")


def evidence_aliases(evidence: Sequence[EvidenceItem]) -> dict[str, str]:
    """Return ``{alias: full_id}`` in prompt order, skipping duplicate IDs."""

    aliases: dict[str, str] = {}
    for item in evidence:
        if item.id not in aliases.values():
            aliases[f"E{len(aliases) + 1}"] = item.id
    return aliases


def alias_for(evidence: Sequence[EvidenceItem]) -> dict[str, str]:
    """Return ``{full_id: alias}``."""

    return {full: alias for alias, full in evidence_aliases(evidence).items()}


def resolve_evidence_id(raw: str, evidence: Sequence[EvidenceItem]) -> str | None:
    """Resolve one cited string to exactly one shown evidence ID, else ``None``."""

    value = raw.strip().strip("[]").strip()
    shown = {item.id: item for item in evidence}
    if value in shown:
        return value

    alias = _ALIAS.fullmatch(value)
    if alias:
        return evidence_aliases(evidence).get(f"E{alias.group(1)}")

    if _HASH.fullmatch(value):
        matches = [full for full in shown if full.endswith(f"::{value}")]
    elif "::" in value:
        path, _, symbol = value.partition("::")
        matches = _by_location(shown.values(), path, symbol)
    elif ":" in value:
        path, _, symbol = value.rpartition(":")
        matches = _by_location(shown.values(), path, symbol)
    else:
        matches = []
    return matches[0] if len(matches) == 1 else None


def _by_location(items, path: str, symbol: str) -> list[str]:
    if not path or not symbol:
        return []
    return [
        item.id for item in items if item.file_path == path and item.symbol == symbol
    ]


def resolve_candidate_citations(
    candidate: RepairCandidate, evidence: Sequence[EvidenceItem]
) -> tuple[RepairCandidate, dict[str, str], list[str]]:
    """Rewrite resolvable citations to full IDs.

    Returns the rewritten candidate, ``{raw: full_id}`` for every non-exact
    citation that was resolved, and the citations that could not be resolved
    (kept verbatim so the confidence gate rejects them).
    """

    resolved: dict[str, str] = {}
    unresolved: list[str] = []
    claims: list[Claim] = []
    for claim in candidate.claims:
        ids: list[str] = []
        for raw in claim.evidence_ids:
            full = resolve_evidence_id(raw, evidence)
            if full is None:
                unresolved.append(raw)
                ids.append(raw)
                continue
            if full != raw:
                resolved[raw] = full
            ids.append(full)
        claims.append(claim.model_copy(update={"evidence_ids": ids}))
    rewritten = candidate.model_copy(update={"claims": claims})
    return rewritten, resolved, list(dict.fromkeys(unresolved))
