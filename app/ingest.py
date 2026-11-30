import glob
import hashlib
import os
from pathlib import Path
from typing import List, Tuple

from openai import OpenAI

from app.pinecone_client import upsert

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OPENAI_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
OPENAI_KEY = os.getenv("OPENAI_API_KEY")
REPO_PATH = os.getenv("PROJECT_REPO_PATH", str(PROJECT_ROOT / "demo_repo"))
NAMESPACE = os.getenv("PINECONE_NAMESPACE", "demo-repo")
CHUNK_LINES = int(os.getenv("CHUNK_LINES", "80"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "60"))
BATCH_SIZE = int(os.getenv("UPSERT_BATCH", "100"))
DISABLE_PINECONE = os.getenv("DISABLE_PINECONE", "0").lower() in (
    "1",
    "true",
    "yes",
)

openai = OpenAI(api_key=OPENAI_KEY) if OPENAI_KEY else None


def chunk_file(
    filepath: str, max_lines: int = CHUNK_LINES, overlap: int = CHUNK_OVERLAP
) -> List[Tuple[str, int, int]]:
    if max_lines <= 0:
        raise ValueError("max_lines must be greater than zero")
    if overlap < 0 or overlap >= max_lines:
        raise ValueError("overlap must be between zero and max_lines - 1")

    text = Path(filepath).read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    chunks = []
    i = 0
    n = len(lines)
    if n == 0:
        return []
    while i < n:
        start = i
        end = min(i + max_lines, n)
        snippet = "\n".join(lines[start:end])
        chunks.append((snippet, start + 1, end))
        if end == n:
            break
        i = i + max_lines - overlap
    return chunks


def make_vector_id(repo: str, file_path: str, start: int, end: int, text: str) -> str:
    identity = f"{repo}\0{file_path}\0{start}\0{end}\0{text}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"{file_path}::{start}-{end}::{digest}"


def embed_texts(texts: List[str]) -> List[List[float]]:
    if openai is None:
        if not DISABLE_PINECONE:
            raise RuntimeError("OPENAI_API_KEY must be set to ingest embeddings")
        # Local test fallback; disabled Pinecone means these are never persisted.
        return [[0.0] * int(os.getenv("PINECONE_EMBED_DIM", "1536")) for _ in texts]
    # OpenAI embeddings (batching)
    resp = openai.embeddings.create(model=OPENAI_MODEL, input=texts)
    embeddings = []
    data = resp.data if hasattr(resp, "data") else resp.get("data", [])
    for d in data:
        emb = (
            getattr(d, "embedding", None)
            if not isinstance(d, dict)
            else d.get("embedding")
        )
        if emb is None:
            emb = (
                getattr(d, "vector", None)
                if not isinstance(d, dict)
                else d.get("vector")
            )
        embeddings.append(emb)
    return embeddings


def ingest(repo_path: str = REPO_PATH, namespace: str = NAMESPACE):
    repo_root = Path(repo_path).resolve()
    py_files = glob.glob(str(repo_root / "**" / "*.py"), recursive=True)
    vectors = []
    total = 0
    for f in py_files:
        chunks = chunk_file(f)
        if not chunks:
            continue
        texts = [c[0] for c in chunks]
        embeddings = embed_texts(texts)
        for (chunk_text, start, end), emb in zip(chunks, embeddings):
            relative_path = Path(f).resolve().relative_to(repo_root).as_posix()
            vector_id = make_vector_id(
                repo_root.name, relative_path, start, end, chunk_text
            )
            metadata = {
                "file_path": relative_path,
                "start_line": start,
                "end_line": end,
                "repo": repo_root.name,
                "chunk_type": "code",
                "text": chunk_text,
            }
            vectors.append((vector_id, emb, metadata))
            total += 1
            if len(vectors) >= BATCH_SIZE:
                upsert(vectors=vectors, namespace=namespace)
                print(f"Upserted {len(vectors)} vectors")
                vectors = []
    if vectors:
        upsert(vectors=vectors, namespace=namespace)
        print(f"Upserted final {len(vectors)} vectors")
    print(f"Ingest complete. Total chunks: {total}")


if __name__ == "__main__":
    print("Starting ingest...")
    ingest()
    print("Ingest complete.")
