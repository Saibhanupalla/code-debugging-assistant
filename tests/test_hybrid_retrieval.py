from app.adapters.embeddings import HashEmbeddingProvider
from app.indexing.python_ast import PythonASTChunker
from app.storage.local_index import LocalHybridIndex


def test_ast_chunker_preserves_symbols_and_lines(tmp_path):
    source = tmp_path / "service.py"
    source.write_text(
        "import math\n\n"
        "class Calculator:\n"
        "    def total(self, values):\n"
        "        return math.fsum(values)\n",
        encoding="utf-8",
    )

    chunks = PythonASTChunker().chunk_file(source, tmp_path)

    symbols = {chunk.symbol: chunk for chunk in chunks}
    assert "<module>" in symbols
    assert "Calculator" in symbols
    assert "Calculator.total" in symbols
    assert symbols["Calculator.total"].start_line == 4
    assert "math" in symbols["Calculator.total"].referenced_names


def test_local_index_is_incremental_and_hybrid(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "cart.py"
    source.write_text(
        "def compute_total(prices):\n"
        "    if not prices:\n"
        "        raise ValueError('empty cart')\n"
        "    return sum(prices)\n",
        encoding="utf-8",
    )
    index = LocalHybridIndex(tmp_path / "index.db", HashEmbeddingProvider(dimension=64))

    first = index.index_repository(str(repo))
    second = index.index_repository(str(repo))
    results = index.search(
        "compute_total empty cart",
        boost_files=["cart.py"],
        boost_symbols=["compute_total"],
    )

    assert first["changed_files"] == 1
    assert first["embedded_chunks"] >= 1
    assert second["changed_files"] == 0
    assert results[0].file_path == "cart.py"
    assert results[0].symbol == "compute_total"
    assert "failure_symbol" in results[0].retrieval_reasons


def test_local_index_removes_deleted_files(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "old.py"
    source.write_text("def old():\n    return 1\n", encoding="utf-8")
    index = LocalHybridIndex(tmp_path / "index.db", HashEmbeddingProvider())
    index.index_repository(str(repo))

    source.unlink()
    stats = index.index_repository(str(repo))

    assert stats["removed_files"] == 1
    assert stats["total_chunks"] == 0
