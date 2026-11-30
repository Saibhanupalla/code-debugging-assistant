import os
import warnings
from typing import List

from openai import OpenAI

from app.pinecone_client import query

OPENAI_KEY = os.getenv("OPENAI_API_KEY")
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
openai = OpenAI(api_key=OPENAI_KEY) if OPENAI_KEY else None

CROSS_ENCODER_MODEL = os.getenv(
    "CROSS_ENCODER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"
)
_reranker = None


def get_reranker():
    global _reranker
    if _reranker is None:
        from sentence_transformers import CrossEncoder

        _reranker = CrossEncoder(CROSS_ENCODER_MODEL)
    return _reranker


def embed_query(text: str) -> List[float]:
    if openai is None:
        raise RuntimeError("OPENAI_API_KEY must be set to retrieve evidence")
    resp = openai.embeddings.create(model=EMBED_MODEL, input=text)
    d = None
    if hasattr(resp, "data"):
        d = resp.data[0]
    elif isinstance(resp, dict):
        d = resp.get("data", [None])[0]
    if d is None:
        raise RuntimeError("Unexpected embedding response shape")
    emb = (
        getattr(d, "embedding", None) if not isinstance(d, dict) else d.get("embedding")
    )
    return emb


def retrieve(
    query_text: str, namespace: str = None, top_k: int = 40, rerank_top: int = 10
):
    qvec = embed_query(query_text)
    res = query(vector=qvec, top_k=top_k, namespace=namespace)
    matches = (
        res.get("matches", [])
        if isinstance(res, dict)
        else getattr(res, "matches", []) or []
    )
    if not matches:
        return []

    candidate_texts = [m["metadata"].get("text", "") for m in matches]
    pair_inputs = [(query_text, t) for t in candidate_texts]
    try:
        reranker = get_reranker()
        scores = reranker.predict(pair_inputs)
        scored = list(zip(matches, [float(s) for s in scores]))
        scored.sort(key=lambda x: x[1], reverse=True)
        top = [s[0] for s in scored[:rerank_top]]
    except Exception as exc:
        warnings.warn(
            f"Cross-encoder reranking unavailable; using vector order: {exc}",
            RuntimeWarning,
            stacklevel=2,
        )
        top = matches[:rerank_top]

    results = []
    for m in top:
        results.append(
            {"id": m["id"], "score": m.get("score"), "metadata": m.get("metadata", {})}
        )
    return results
