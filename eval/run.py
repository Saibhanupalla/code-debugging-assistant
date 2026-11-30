from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from app.adapters.embeddings import HashEmbeddingProvider
from app.diagnostics.pytest_parser import (
    build_retrieval_query,
    parse_pytest_output,
)
from app.storage.local_index import LocalHybridIndex
from eval import get_cases, materialize_suite
from eval.metrics import RetrievalCaseResult, retrieval_summary

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_retrieval_evaluation(
    modes: tuple[str, ...] = ("lexical", "dense", "hybrid"),
) -> dict:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    by_mode: dict[str, list[RetrievalCaseResult]] = {mode: [] for mode in modes}
    with tempfile.TemporaryDirectory(prefix="repair_eval_") as temp:
        materialized = {
            item.case_id: item for item in materialize_suite(Path(temp) / "cases")
        }
        for case in get_cases():
            item = materialized[case.case_id]
            baseline = subprocess.run(
                [sys.executable, "-m", "pytest", "-q"],
                cwd=item.repo,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            pytest_output = f"{baseline.stdout}\n{baseline.stderr}"
            failures = parse_pytest_output(pytest_output)
            query, boost_files, boost_symbols = build_retrieval_query(
                case.symptom, failures
            )
            index = LocalHybridIndex(
                Path(temp) / "indexes" / f"{case.case_id}.db",
                HashEmbeddingProvider(dimension=256),
            )
            index.index_repository(str(item.repo))
            for mode in modes:
                started = time.monotonic()
                evidence = index.search(
                    query,
                    top_k=10,
                    boost_files=boost_files,
                    boost_symbols=boost_symbols,
                    mode=mode,
                )
                duration_ms = int((time.monotonic() - started) * 1000)
                file_rank = None
                symbol_rank = None
                if case.fault:
                    file_rank = next(
                        (
                            evidence_item.rank
                            for evidence_item in evidence
                            if evidence_item.file_path == case.fault.file
                        ),
                        None,
                    )
                    symbol_rank = next(
                        (
                            evidence_item.rank
                            for evidence_item in evidence
                            if evidence_item.file_path == case.fault.file
                            and evidence_item.symbol
                            and (
                                evidence_item.symbol == case.fault.symbol
                                or evidence_item.symbol.endswith(
                                    f".{case.fault.symbol}"
                                )
                            )
                        ),
                        None,
                    )
                by_mode[mode].append(
                    RetrievalCaseResult(
                        case_id=case.case_id,
                        category=case.kind.value,
                        mode=mode,
                        baseline_failed=baseline.returncode != 0,
                        gold_file_rank=file_rank,
                        gold_symbol_rank=symbol_rank,
                        top_file=evidence[0].file_path if evidence else None,
                        duration_ms=duration_ms,
                    )
                )

    summaries = {mode: retrieval_summary(results) for mode, results in by_mode.items()}
    primary_mode = "hybrid" if "hybrid" in by_mode else modes[0]
    primary = summaries[primary_mode]
    return {
        "run_id": run_id,
        "scope": "deterministic_retrieval",
        "config": {
            "cases": len(get_cases()),
            "repairable_cases": 15,
            "refusal_controls": 3,
            "embedding": "hash-256",
            "modes": list(modes),
            "python": sys.version.split()[0],
            "repair_generation": "not_run",
            "sandbox_verification": "not_run",
        },
        "metrics": {f"{primary_mode}_{name}": value for name, value in primary.items()},
        "ablations": summaries,
        "cases": [result.to_dict() for result in by_mode[primary_mode]],
    }


def write_report(report: dict, reports_dir: Path) -> None:
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "evaluation.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# Evaluation report",
        "",
        f"Run: `{report['run_id']}`",
        "",
        "This checked-in report measures deterministic retrieval only. Repair, "
        "sandbox, cost, and refusal metrics remain explicitly `not_run` until "
        "a configured model and OrbStack engine are available.",
        "",
        "## Retrieval ablations",
        "",
        "| Mode | File R@1 | File R@3 | Symbol R@3 | Symbol R@10 | File MRR |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for mode, metrics in report["ablations"].items():
        lines.append(
            f"| {mode} | {metrics['file_recall_at_1']:.3f} | "
            f"{metrics['file_recall_at_3']:.3f} | "
            f"{metrics['symbol_recall_at_3']:.3f} | "
            f"{metrics['symbol_recall_at_10']:.3f} | "
            f"{metrics['file_mrr']:.3f} |"
        )
    lines.extend(
        [
            "",
            "## Validity notes",
            "",
            "- Fifteen repairable cases and three refusal controls are materialized "
            "as independent repositories.",
            "- Sealed tests and gold fault metadata remain outside indexed repos.",
            "- No hosted model calls are made by this retrieval evaluation.",
            "- Do not convert these localization results into repair-success claims.",
            "",
        ]
    )
    (reports_dir / "evaluation.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--modes",
        nargs="+",
        choices=["lexical", "dense", "hybrid"],
        default=["lexical", "dense", "hybrid"],
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=PROJECT_ROOT / "reports",
    )
    args = parser.parse_args()
    report = run_retrieval_evaluation(tuple(args.modes))
    write_report(report, args.reports_dir)
    print(json.dumps(report["ablations"], indent=2))


if __name__ == "__main__":
    main()
