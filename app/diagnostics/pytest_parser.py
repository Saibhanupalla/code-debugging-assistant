from __future__ import annotations

import re
from pathlib import Path

from app.domain.models import PytestFailure, PytestFrame

FAILURE_HEADER_RE = re.compile(r"^_{3,}\s+(.+?)\s+_{3,}$", re.MULTILINE)
FRAME_RE = re.compile(
    r"^(?P<file>(?:[A-Za-z]:)?[^:\n]+\.py):(?P<line>\d+):"
    r"(?:\s+in\s+(?P<function>[^\n]+))?",
    re.MULTILINE,
)
EXCEPTION_RE = re.compile(
    r"^E\s+(?P<type>[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception))"
    r"(?::\s*(?P<message>.*))?$",
    re.MULTILINE,
)
FAILED_RE = re.compile(
    r"^FAILED\s+(?P<id>[^\s]+?\.py::[^\s]+)(?:\s+-\s+(?P<reason>.*))?$",
    re.MULTILINE,
)
ASSERT_RE = re.compile(r"^E\s+assert\s+(?P<actual>.+?)\s+==\s+(?P<expected>.+)$")


def parse_pytest_output(output: str) -> list[PytestFailure]:
    if not output.strip():
        return []
    summaries = list(FAILED_RE.finditer(output))
    headers = list(FAILURE_HEADER_RE.finditer(output))
    if not summaries and not headers:
        return [_parse_block(output, None)]

    failures: list[PytestFailure] = []
    if headers:
        for index, header in enumerate(headers):
            end = (
                headers[index + 1].start() if index + 1 < len(headers) else len(output)
            )
            block = output[header.end() : end]
            summary = _matching_summary(summaries, header.group(1))
            failures.append(_parse_block(block, summary, header.group(1)))
    else:
        failures.extend(_parse_block(match.group(0), match) for match in summaries)
    return failures


def _matching_summary(
    summaries: list[re.Match[str]], test_name: str
) -> re.Match[str] | None:
    for summary in summaries:
        if test_name in summary.group("id"):
            return summary
    return None


def _parse_block(
    block: str,
    summary: re.Match[str] | None,
    header_name: str | None = None,
) -> PytestFailure:
    test_id = summary.group("id") if summary else None
    test_file = test_id.split("::", 1)[0] if test_id else None
    test_name = test_id.split("::")[-1] if test_id else header_name
    frames = [
        PytestFrame(
            file_path=_normalize_path(match.group("file")),
            line=int(match.group("line")),
            function=(match.group("function") or "").strip() or None,
        )
        for match in FRAME_RE.finditer(block)
    ]
    exception = EXCEPTION_RE.search(block)
    expected = None
    actual = None
    for line in block.splitlines():
        assertion = ASSERT_RE.match(line.strip())
        if assertion:
            actual = assertion.group("actual")
            expected = assertion.group("expected")
            break
    return PytestFailure(
        test_id=test_id,
        test_file=_normalize_path(test_file) if test_file else None,
        test_name=test_name,
        exception_type=exception.group("type") if exception else None,
        exception_message=(exception.group("message") or "").strip()
        if exception
        else None,
        expected=expected,
        actual=actual,
        frames=frames,
        raw_excerpt=block.strip()[-8_000:],
    )


def _normalize_path(value: str) -> str:
    path = value.strip().replace("\\", "/")
    try:
        return Path(path).as_posix()
    except ValueError:
        return path


def build_retrieval_query(
    bug_report: str, failures: list[PytestFailure]
) -> tuple[str, list[str], list[str]]:
    terms = [bug_report.strip()]
    boost_files: list[str] = []
    boost_symbols: list[str] = []
    for failure in failures:
        terms.extend(
            value
            for value in (
                failure.test_name,
                failure.exception_type,
                failure.exception_message,
                failure.actual,
                failure.expected,
            )
            if value
        )
        if failure.test_file:
            boost_files.append(failure.test_file)
        for frame in failure.frames:
            boost_files.append(frame.file_path)
            if frame.function:
                boost_symbols.append(frame.function)
                terms.append(frame.function)
    query = "\n".join(dict.fromkeys(term for term in terms if term))
    return query, list(dict.fromkeys(boost_files)), list(dict.fromkeys(boost_symbols))
