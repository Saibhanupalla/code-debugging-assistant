from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from app.domain.models import EvidenceItem
from app.indexing.python_ast import PythonASTChunker, SourceChunk
from app.ports.interfaces import EmbeddingProvider

QUERY_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class LocalHybridIndex:
    def __init__(
        self,
        database_path: str | Path,
        embedding_provider: EmbeddingProvider,
        chunker: PythonASTChunker | None = None,
    ):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.embedding_provider = embedding_provider
        self.chunker = chunker or PythonASTChunker()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS indexed_files (
                    file_path TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    symbol_kind TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    is_test INTEGER NOT NULL,
                    metadata TEXT NOT NULL,
                    embedding BLOB NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chunks_path ON chunks(file_path);
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    id UNINDEXED,
                    file_path,
                    symbol,
                    text,
                    tokenize='unicode61 tokenchars _'
                );
                """
            )

    def index_repository(self, repo_path: str) -> dict[str, int]:
        root = Path(repo_path).resolve()
        current_files = {
            path.relative_to(root).as_posix(): path
            for path in root.rglob("*.py")
            if not self._ignored(path, root)
        }
        with self._connect() as connection:
            existing = {
                row["file_path"]: row["content_hash"]
                for row in connection.execute(
                    "SELECT file_path, content_hash FROM indexed_files"
                )
            }

        changed: list[tuple[str, Path, str]] = []
        for relative_path, path in current_files.items():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if existing.get(relative_path) != digest:
                changed.append((relative_path, path, digest))
        removed = sorted(set(existing) - set(current_files))

        chunk_count = 0
        for relative_path, path, digest in changed:
            chunks = self.chunker.chunk_file(path, root)
            self._replace_file(relative_path, digest, chunks)
            chunk_count += len(chunks)
        if removed:
            with self._connect() as connection:
                for relative_path in removed:
                    self._delete_file(connection, relative_path)

        with self._connect() as connection:
            total = connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        return {
            "changed_files": len(changed),
            "removed_files": len(removed),
            "embedded_chunks": chunk_count,
            "total_chunks": int(total),
        }

    def search(
        self,
        query: str,
        *,
        top_k: int = 10,
        boost_files: Sequence[str] = (),
        boost_symbols: Sequence[str] = (),
        mode: str = "hybrid",
    ) -> list[EvidenceItem]:
        if mode not in {"hybrid", "lexical", "dense"}:
            raise ValueError("mode must be hybrid, lexical, or dense")
        candidate_limit = max(top_k * 4, 20)
        lexical = (
            self._lexical_search(query, candidate_limit)
            if mode in {"hybrid", "lexical"}
            else []
        )
        dense = (
            self._dense_search(query, candidate_limit)
            if mode in {"hybrid", "dense"}
            else []
        )
        ranks: dict[str, float] = defaultdict(float)
        reasons: dict[str, list[str]] = defaultdict(list)
        for name, results in (("lexical", lexical), ("dense", dense)):
            for rank, (chunk_id, _score) in enumerate(results, start=1):
                ranks[chunk_id] += 1.0 / (60 + rank)
                reasons[chunk_id].append(f"{name}_rank:{rank}")

        normalized_files = {Path(path).as_posix() for path in boost_files if path}
        normalized_symbols = {symbol for symbol in boost_symbols if symbol}
        rows = self._fetch_chunks(list(ranks))
        for row in rows:
            if row["file_path"] in normalized_files:
                ranks[row["id"]] += 0.08
                reasons[row["id"]].append("stack_frame_file")
            if row["symbol"] in normalized_symbols or any(
                row["symbol"].endswith(f".{symbol}") for symbol in normalized_symbols
            ):
                ranks[row["id"]] += 0.1
                reasons[row["id"]].append("failure_symbol")

        rows.sort(key=lambda row: (-ranks[row["id"]], row["file_path"], row["id"]))
        return [
            self._to_evidence(
                row,
                score=ranks[row["id"]],
                rank=rank,
                reasons=reasons[row["id"]],
            )
            for rank, row in enumerate(rows[:top_k], start=1)
        ]

    def _replace_file(
        self, relative_path: str, digest: str, chunks: list[SourceChunk]
    ) -> None:
        vectors = self.embedding_provider.embed_documents(
            [self._embedding_text(chunk) for chunk in chunks]
        )
        with self._connect() as connection:
            self._delete_file(connection, relative_path)
            for chunk, vector in zip(chunks, vectors):
                array = np.asarray(vector, dtype=np.float32)
                metadata = json.dumps(
                    {
                        "imports": chunk.imports,
                        "referenced_names": chunk.referenced_names,
                        "content_hash": chunk.content_hash,
                    }
                )
                connection.execute(
                    """
                    INSERT INTO chunks(
                        id, file_path, symbol, symbol_kind, start_line, end_line,
                        text, is_test, metadata, embedding
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.id,
                        chunk.file_path,
                        chunk.symbol,
                        chunk.symbol_kind,
                        chunk.start_line,
                        chunk.end_line,
                        chunk.text,
                        int(chunk.is_test),
                        metadata,
                        array.tobytes(),
                    ),
                )
                connection.execute(
                    "INSERT INTO chunks_fts(id, file_path, symbol, text) "
                    "VALUES (?, ?, ?, ?)",
                    (chunk.id, chunk.file_path, chunk.symbol, chunk.text),
                )
            connection.execute(
                "INSERT INTO indexed_files(file_path, content_hash) VALUES (?, ?) "
                "ON CONFLICT(file_path) DO UPDATE SET content_hash=excluded.content_hash",
                (relative_path, digest),
            )

    def _delete_file(self, connection: sqlite3.Connection, relative_path: str) -> None:
        ids = [
            row[0]
            for row in connection.execute(
                "SELECT id FROM chunks WHERE file_path = ?", (relative_path,)
            )
        ]
        for chunk_id in ids:
            connection.execute("DELETE FROM chunks_fts WHERE id = ?", (chunk_id,))
        connection.execute("DELETE FROM chunks WHERE file_path = ?", (relative_path,))
        connection.execute(
            "DELETE FROM indexed_files WHERE file_path = ?", (relative_path,)
        )

    def _lexical_search(self, query: str, limit: int) -> list[tuple[str, float]]:
        tokens = QUERY_TOKEN_RE.findall(query.lower())
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{token}"' for token in dict.fromkeys(tokens))
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT id, bm25(chunks_fts) AS score FROM chunks_fts "
                    "WHERE chunks_fts MATCH ? ORDER BY score LIMIT ?",
                    (fts_query, limit),
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        return [(row["id"], -float(row["score"])) for row in rows]

    def _dense_search(self, query: str, limit: int) -> list[tuple[str, float]]:
        query_vector = np.asarray(
            self.embedding_provider.embed_query(query), dtype=np.float32
        )
        with self._connect() as connection:
            rows = connection.execute("SELECT id, embedding FROM chunks").fetchall()
        scored = []
        for row in rows:
            vector = np.frombuffer(row["embedding"], dtype=np.float32)
            if vector.size != query_vector.size:
                continue
            score = float(np.dot(query_vector, vector))
            scored.append((row["id"], score))
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored[:limit]

    def _fetch_chunks(self, chunk_ids: list[str]) -> list[sqlite3.Row]:
        if not chunk_ids:
            return []
        placeholders = ",".join("?" for _ in chunk_ids)
        with self._connect() as connection:
            return connection.execute(
                f"SELECT * FROM chunks WHERE id IN ({placeholders})", chunk_ids
            ).fetchall()

    @staticmethod
    def _embedding_text(chunk: SourceChunk) -> str:
        return (
            f"path {chunk.file_path}\nsymbol {chunk.symbol}\n"
            f"imports {' '.join(chunk.imports)}\n{chunk.text}"
        )

    @staticmethod
    def _ignored(path: Path, root: Path) -> bool:
        relative_parts = path.relative_to(root).parts
        return any(
            part in {".git", ".venv", "venv", "__pycache__", ".repair-clerk"}
            for part in relative_parts
        )

    @staticmethod
    def _to_evidence(
        row: sqlite3.Row,
        *,
        score: float,
        rank: int,
        reasons: list[str],
    ) -> EvidenceItem:
        return EvidenceItem(
            id=row["id"],
            file_path=row["file_path"],
            start_line=row["start_line"],
            end_line=row["end_line"],
            text=row["text"],
            symbol=row["symbol"],
            symbol_kind=row["symbol_kind"],
            is_test=bool(row["is_test"]),
            score=score,
            rank=rank,
            retrieval_reasons=reasons,
            metadata=json.loads(row["metadata"]),
        )
