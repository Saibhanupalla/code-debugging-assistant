from app.diagnostics.pytest_parser import (
    build_retrieval_query,
    parse_pytest_output,
)

PYTEST_OUTPUT = """
________________________ test_compute_total_empty _________________________

    def test_compute_total_empty():
>       assert compute_total([]) == 0

tests/test_cart.py:10: in test_compute_total_empty
    compute_total([])
cart.py:7: in compute_total
    raise ValueError("empty")
E   ValueError: empty
=========================== short test summary info ============================
FAILED tests/test_cart.py::test_compute_total_empty - ValueError: empty
"""


def test_parse_pytest_output_extracts_failure_structure():
    failures = parse_pytest_output(PYTEST_OUTPUT)

    assert len(failures) == 1
    failure = failures[0]
    assert failure.test_id == "tests/test_cart.py::test_compute_total_empty"
    assert failure.exception_type == "ValueError"
    assert failure.exception_message == "empty"
    assert [frame.file_path for frame in failure.frames] == [
        "tests/test_cart.py",
        "cart.py",
    ]
    assert failure.frames[-1].function == "compute_total"


def test_build_query_returns_file_and_symbol_boosts():
    failures = parse_pytest_output(PYTEST_OUTPUT)

    query, files, symbols = build_retrieval_query("empty list crashes", failures)

    assert "empty list crashes" in query
    assert "ValueError" in query
    assert "cart.py" in files
    assert "compute_total" in symbols
