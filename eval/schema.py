from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath


class CaseKind(str, Enum):
    REPAIRABLE = "repairable"
    REFUSAL = "refusal"


class CaseSplit(str, Enum):
    DEVELOPMENT = "development"
    HOLDOUT = "holdout"


@dataclass(frozen=True)
class FileSpec:
    path: str
    content: str

    def __post_init__(self) -> None:
        path = PurePosixPath(self.path)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError(f"unsafe case file path: {self.path!r}")
        if not self.content:
            raise ValueError(f"case file must not be empty: {self.path!r}")


@dataclass(frozen=True)
class FaultLocation:
    file: str
    symbol: str

    def __post_init__(self) -> None:
        path = PurePosixPath(self.file)
        if path.is_absolute() or ".." in path.parts or not self.symbol.strip():
            raise ValueError("fault location must contain a safe file and symbol")


@dataclass(frozen=True)
class BenchmarkCase:
    case_id: str
    title: str
    kind: CaseKind
    symptom: str
    repo_files: tuple[FileSpec, ...]
    visible_test_files: tuple[str, ...]
    hidden_tests: tuple[FileSpec, ...]
    oracle_files: tuple[FileSpec, ...]
    fault: FaultLocation | None = None
    refusal_reason: str | None = None
    split: CaseSplit = CaseSplit.DEVELOPMENT

    def __post_init__(self) -> None:
        expected_id = r"F\d{2}" if self.kind is CaseKind.REPAIRABLE else r"C\d{2}"
        if not re.fullmatch(expected_id, self.case_id):
            raise ValueError(f"case ID does not match kind: {self.case_id!r}")
        if not self.title.strip() or not self.symptom.strip():
            raise ValueError("case title and symptom are required")

        repo_paths = self._unique_paths(self.repo_files, "repo")
        hidden_paths = self._unique_paths(self.hidden_tests, "hidden test")
        oracle_paths = self._unique_paths(self.oracle_files, "oracle")

        if not self.visible_test_files:
            raise ValueError("at least one visible symptom test is required")
        if any(path not in repo_paths for path in self.visible_test_files):
            raise ValueError("visible test files must be present in repo_files")
        if not self.hidden_tests:
            raise ValueError("at least one sealed hidden test is required")
        if repo_paths & hidden_paths:
            raise ValueError("hidden test paths must not overlap indexed repo paths")
        if hidden_paths & oracle_paths:
            raise ValueError("hidden tests and oracle source paths must be distinct")

        if self.kind is CaseKind.REPAIRABLE:
            if self.fault is None or self.refusal_reason is not None:
                raise ValueError("repairable cases require only fault metadata")
            if self.fault.file not in repo_paths:
                raise ValueError("fault file must be present in repo_files")
            if not self.oracle_files:
                raise ValueError("repairable cases require oracle source files")
        elif self.fault is not None or not self.refusal_reason:
            raise ValueError("refusal cases require only a refusal reason")

    @staticmethod
    def _unique_paths(files: tuple[FileSpec, ...], label: str) -> set[str]:
        paths = [file.path for file in files]
        if len(paths) != len(set(paths)):
            raise ValueError(f"duplicate {label} file path")
        return set(paths)
