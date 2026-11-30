from app.ingest import chunk_file, make_vector_id


def test_chunk_file_preserves_newlines_and_line_ranges(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text("first\nsecond\nthird\n", encoding="utf-8")

    chunks = chunk_file(str(source), max_lines=2, overlap=1)

    assert chunks == [
        ("first\nsecond", 1, 2),
        ("second\nthird", 2, 3),
    ]


def test_chunk_file_rejects_invalid_overlap(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text("first\n", encoding="utf-8")

    try:
        chunk_file(str(source), max_lines=2, overlap=2)
    except ValueError as exc:
        assert "overlap" in str(exc)
    else:
        raise AssertionError("invalid overlap should raise ValueError")


def test_vector_id_is_stable_and_content_addressed():
    first = make_vector_id("repo", "cart.py", 1, 2, "one\ntwo")
    repeated = make_vector_id("repo", "cart.py", 1, 2, "one\ntwo")
    changed = make_vector_id("repo", "cart.py", 1, 2, "one\nchanged")

    assert first == repeated
    assert first != changed
    assert first.startswith("cart.py::1-2::")
