import os
from pinecone import Pinecone, ServerlessSpec

# Toggle to disable Pinecone for testing
DISABLE_PINECONE = os.getenv("DISABLE_PINECONE", "0").lower() in ("1", "true", "yes")

PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "smart-repair")
EMBED_DIM = int(os.getenv("PINECONE_EMBED_DIM", "1536"))   # MUST match your embedding model (text-embedding-3-large = 1536)

pc = None
index = None


def init_pinecone():
    """Initializes Pinecone using the new 2024+ SDK."""
    global pc, index

    if DISABLE_PINECONE:
        print("Pinecone disabled via DISABLE_PINECONE=1.")
        pc = None
        index = None
        return

    if not PINECONE_API_KEY:
        raise RuntimeError("PINECONE_API_KEY must be set")

    # Initialize modern Pinecone client
    pc = Pinecone(api_key=PINECONE_API_KEY)

    # Get list of existing indexes
    indexes = pc.list_indexes().names()

    # Create index if not present
    if INDEX_NAME not in indexes:
        print(f"Creating Pinecone index '{INDEX_NAME}' (dimension={EMBED_DIM})...")
        pc.create_index(
            name="code-debugging-assistant",
            dimension=1536,
            spec=ServerlessSpec(cloud="aws", region="us-east-1")
        )

    # Connect to index
    index = pc.Index(INDEX_NAME)
    print(f"Pinecone index '{INDEX_NAME}' initialized.")


def upsert(vectors, namespace=None):
    """Upsert list of (id, vector, metadata) into Pinecone."""
    if DISABLE_PINECONE:
        return None
    if index is None:
        init_pinecone()
    return index.upsert(vectors=vectors, namespace=namespace)


def query(vector, top_k=30, namespace=None, filter=None):
    if DISABLE_PINECONE:
        return {"matches": []}
    if index is None:
        init_pinecone()
    return index.query(
        vector=vector,
        top_k=top_k,
        include_metadata=True,
        namespace=namespace,
        filter=filter,
    )


def fetch_by_id(ids, namespace=None):
    if DISABLE_PINECONE:
        return {}
    if index is None:
        init_pinecone()
    return index.fetch(ids=ids, namespace=namespace)