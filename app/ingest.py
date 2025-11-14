import os
import glob
from pathlib import Path
from typing import List, Tuple

from openai import OpenAI

from pinecone_client import upsert

OPENAI_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
OPENAI_KEY = os.getenv("OPENAI_API_KEY")
REPO_PATH = os.getenv("PROJECT_REPO_PATH", "../../demo_repo")
NAMESPACE = os.getenv("PINECONE_NAMESPACE", "demo-repo")
CHUNK_LINES = int(os.getenv("CHUNK_LINES", "80"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "60"))
BATCH_SIZE = int(os.getenv("UPSERT_BATCH", "100"))

if not OPENAI_KEY and not os.getenv("DISABLE_PINECONE", "0").lower() in ("1", "true", "yes"):
    raise RuntimeError("OPENAI_API_KEY must be set in environment")

openai = OpenAI(api_key=OPENAI_KEY) if OPENAI_KEY else None


def chunk_file(filepath: str, max_lines: int = CHUNK_LINES, overlap: int = CHUNK_OVERLAP) -> List[Tuple[str, int, int]]:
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
        snippet = "".join(lines[start:end])
        chunks.append((snippet, start + 1, end))
        if end == n:
            break
        i = i + max_lines - overlap
    return chunks


def embed_texts(texts: List[str]) -> List[List[float]]:
    if openai is None:
        # local testing fallback: return zero vectors (not ideal but allows testing)
        return [[0.0] * int(os.getenv("PINECONE_EMBED_DIM", "1536")) for _ in texts]
    # OpenAI embeddings (batching)
    resp = openai.embeddings.create(model=OPENAI_MODEL, input=texts)
    embeddings = []
    for d in getattr(resp, "data", []) or resp.get("data", []):
        emb = getattr(d, "embedding", None) if not isinstance(d, dict) else d.get("embedding")
        if emb is None:
            emb = getattr(d, "vector", None) if not isinstance(d, dict) else d.get("vector")
        embeddings.append(emb)
    return embeddings


def ingest(repo_path: str = REPO_PATH, namespace: str = NAMESPACE):
    py_files = glob.glob(str(Path(repo_path) / "**" / "*.py"), recursive=True)
    vectors = []
    total = 0
    for f in py_files:
        chunks = chunk_file(f)
        if not chunks:
            continue
        texts = [c[0] for c in chunks]
        embeddings = embed_texts(texts)
        for (chunk_text, start, end), emb in zip(chunks, embeddings):
            vector_id = f"{Path(f).name}::{start}-{end}::{abs(hash(chunk_text))}"
            metadata = {
                "file_path": str(Path(f).resolve()),
                "start_line": start,
                "end_line": end,
                "repo": Path(repo_path).name,
                "chunk_type": "code",
                "text": chunk_text[:2000],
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