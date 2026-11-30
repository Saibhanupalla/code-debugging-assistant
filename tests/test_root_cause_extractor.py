from app.root_cause_extractor import extract_root_cause


def test_root_cause_is_deterministic_for_same_evidence():
    matches = [
        {
            "id": "cart.py::1-3::abc",
            "metadata": {
                "file_path": "cart.py",
                "start_line": 1,
                "end_line": 3,
                "text": "def compute_total(prices):\n    raise ValueError('empty')",
            },
        },
        {
            "id": "test_cart.py::1-3::def",
            "metadata": {
                "file_path": "tests/test_cart.py",
                "start_line": 1,
                "end_line": 3,
                "text": "def test_empty():\n    assert compute_total([]) == 0",
            },
        },
    ]

    first = extract_root_cause(matches, "empty list crash")
    second = extract_root_cause(matches, "empty list crash")

    assert first == second
    assert first["root_cause"].startswith("Functions do not handle empty inputs")
    assert first["likely_sources"] == {
        "cart.py": 0.5,
        "tests/test_cart.py": 0.5,
    }
    assert first["root_cause_chain"][0].startswith("Test failures observed in:")
