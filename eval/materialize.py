from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .cases import get_cases
from .schema import BenchmarkCase, FileSpec


@dataclass(frozen=True)
class MaterializedCase:
    case_id: str
    root: Path
    repo: Path
    oracle: Path


def _write_files(root: Path, files: tuple[FileSpec, ...]) -> None:
    for file in files:
        destination = root / file.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(file.content, encoding="utf-8")


def _oracle_metadata(case: BenchmarkCase) -> dict[str, object]:
    fault = None
    if case.fault is not None:
        fault = {"file": case.fault.file, "symbol": case.fault.symbol}
    return {
        "id": case.case_id,
        "title": case.title,
        "kind": case.kind.value,
        "split": case.split.value,
        "symptom": case.symptom,
        "visible_test_files": list(case.visible_test_files),
        "hidden_test_files": [file.path for file in case.hidden_tests],
        "gold_fault": fault,
        "refusal_reason": case.refusal_reason,
    }


def materialize_case(
    case: BenchmarkCase,
    destination: Path | str,
    *,
    overwrite: bool = False,
) -> MaterializedCase:
    destination = Path(destination)
    case_root = destination / case.case_id
    if case_root.exists():
        if not overwrite:
            raise FileExistsError(case_root)
        shutil.rmtree(case_root)

    repo = case_root / "repo"
    oracle = case_root / "oracle"
    fixed = oracle / "fixed"
    hidden = oracle / "hidden_tests"
    repo.mkdir(parents=True)
    fixed.mkdir(parents=True)
    hidden.mkdir(parents=True)

    _write_files(repo, case.repo_files)
    _write_files(fixed, case.oracle_files)
    _write_files(hidden, case.hidden_tests)
    (oracle / "manifest.json").write_text(
        json.dumps(_oracle_metadata(case), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return MaterializedCase(
        case_id=case.case_id,
        root=case_root,
        repo=repo,
        oracle=oracle,
    )


def materialize_suite(
    destination: Path | str,
    cases: Iterable[BenchmarkCase] | None = None,
    *,
    overwrite: bool = False,
) -> tuple[MaterializedCase, ...]:
    selected = tuple(get_cases() if cases is None else cases)
    ids = [case.case_id for case in selected]
    if len(ids) != len(set(ids)):
        raise ValueError("benchmark case IDs must be unique")

    return tuple(
        materialize_case(case, destination, overwrite=overwrite) for case in selected
    )
