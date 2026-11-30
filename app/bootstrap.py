from __future__ import annotations

import hashlib
import os
from pathlib import Path

from app.adapters.embeddings import (
    HashEmbeddingProvider,
    OpenAIEmbeddingProvider,
)
from app.adapters.openai_repair import OpenAIRepairGenerator
from app.adapters.unavailable import (
    UnavailableRepairGenerator,
    UnavailableSandbox,
)
from app.services.calibration import LogisticCalibrator
from app.services.repair_loop import RepairLoop
from app.services.repair_service import RepairService
from app.storage.local_index import LocalHybridIndex
from app.storage.pinecone_index import PineconeIndexAdapter
from app.storage.trace_store import SQLiteTraceRepository

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(
    os.getenv("REPAIR_CLERK_DATA_DIR", str(PROJECT_ROOT / ".repair-clerk"))
).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
TRACE_REPOSITORY = SQLiteTraceRepository(DATA_DIR / "traces.db")


def build_repair_service(repo_path: str) -> RepairService:
    repo_hash = hashlib.sha256(str(Path(repo_path).resolve()).encode()).hexdigest()[:16]
    if os.getenv("INDEX_BACKEND", "local").lower() == "pinecone":
        index = PineconeIndexAdapter(
            namespace=os.getenv("PINECONE_NAMESPACE", Path(repo_path).name)
        )
    else:
        embedding = _embedding_provider()
        index = LocalHybridIndex(
            DATA_DIR / "indexes" / f"{repo_hash}.db",
            embedding,
        )
    generator = _repair_generator()
    sandbox = _sandbox()
    calibration_path = Path(
        os.getenv(
            "CONFIDENCE_MODEL_PATH",
            str(DATA_DIR / "confidence-calibration.json"),
        )
    )
    loop = RepairLoop(
        generator=generator,
        sandbox=sandbox,
        confidence_threshold=float(os.getenv("CONFIDENCE_THRESHOLD", "0.9")),
        calibrator=LogisticCalibrator.load(calibration_path)
        if calibration_path.exists()
        else None,
    )
    return RepairService(
        index=index,
        repair_loop=loop,
        traces=TRACE_REPOSITORY,
        retrieval_mode=os.getenv("RETRIEVAL_MODE", "hybrid"),
        retrieval_top_k=int(os.getenv("RETRIEVAL_TOP_K", "10")),
    )


def _embedding_provider():
    backend = os.getenv("EMBEDDING_BACKEND", "hash").lower()
    api_key = os.getenv("OPENAI_API_KEY")
    if backend == "openai":
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is required when EMBEDDING_BACKEND=openai"
            )
        return OpenAIEmbeddingProvider(
            api_key=api_key,
            model=os.getenv("EMBED_MODEL", "text-embedding-3-small"),
            dimension=int(os.getenv("PINECONE_EMBED_DIM", "1536")),
        )
    return HashEmbeddingProvider(dimension=int(os.getenv("HASH_EMBED_DIM", "256")))


def _repair_generator():
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return UnavailableRepairGenerator()
    return OpenAIRepairGenerator(
        api_key=api_key,
        model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        max_tokens=int(os.getenv("LLM_MAX_TOKENS", "4000")),
        timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "90")),
        max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
    )


def _sandbox():
    try:
        from app.sandbox.adapter import DomainDockerSandbox

        return DomainDockerSandbox()
    except (ImportError, OSError):
        return UnavailableSandbox()
