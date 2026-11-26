"""Task 2 - Stable IDs, upserts, incremental re-indexing, delete by source."""
import hashlib
import json
import os
import uuid
from pathlib import Path

from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer

from chunk_meta import build_chunks

COLLECTION = "chunks_stable"
NAMESPACE = uuid.UUID("6f1c2f0e-8a52-4c35-9a0b-3d6b1b0e7c11")  # any fixed UUID
MANIFEST = Path("file_hashes.json")

client = QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"))
_model = None


def model():
    global _model
    if _model is None:
        _model = SentenceTransformer("all-MiniLM-L6-v2")  # 384-d
    return _model


# ------------------------------------------------------------ collection
def ensure_collection(recreate=False):
    if recreate and client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    if not client.collection_exists(COLLECTION):
        client.create_collection(
            COLLECTION,
            vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE),
        )
        client.create_payload_index(
            COLLECTION, field_name="source", field_schema=models.PayloadSchemaType.KEYWORD
        )


def count():
    return client.count(COLLECTION, exact=True).count


# ------------------------------------------------------------------- ids
def chunk_id(source, page, chunk_index):
    return str(uuid.uuid5(NAMESPACE, f"{source}:{page}:{chunk_index}"))


def content_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def source_filter(source):
    return models.Filter(must=[
        models.FieldCondition(key="source", match=models.MatchValue(value=source))
    ])


def ids_for_source(source):
    ids, offset = set(), None
    while True:
        points, offset = client.scroll(
            COLLECTION, scroll_filter=source_filter(source), limit=256,
            offset=offset, with_payload=False, with_vectors=False,
        )
        ids |= {str(p.id) for p in points}
        if offset is None:
            return ids


# ------------------------------------------------------------ file hash
def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _load_manifest():
    return json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}


def _save_manifest(m):
    MANIFEST.write_text(json.dumps(m, indent=2))


# ----------------------------------------------------------------- index
def index_file(path, force=False):
    """Incremental upsert. Only new / changed chunks are embedded and written.
    Bonus: unchanged files (same SHA-256) are skipped unless force=True."""
    path = Path(path)
    source = path.name
    manifest = _load_manifest()
    fhash = file_sha256(path)
    if not force and manifest.get(source) == fhash:
        print(f"  [skip] {source}: file hash unchanged")
        return {"skipped": True}

    chunks = build_chunks(path)
    ids = [chunk_id(c["source"], c["page"], c["chunk_index"]) for c in chunks]

    # what is already stored under these ids?
    existing = client.retrieve(COLLECTION, ids=ids, with_payload=["content_hash"], with_vectors=False)
    old = {str(p.id): p.payload.get("content_hash") for p in existing}

    to_write, new, replaced = [], 0, 0
    for c, pid in zip(chunks, ids):
        c["content_hash"] = content_hash(c["text"])
        if pid not in old:
            new += 1
            to_write.append((pid, c))
        elif old[pid] != c["content_hash"]:
            replaced += 1
            to_write.append((pid, c))

    if to_write:
        vectors = model().encode([c["text"] for _, c in to_write], normalize_embeddings=True)
        client.upsert(COLLECTION, points=[
            models.PointStruct(id=pid, vector=v.tolist(), payload=c)
            for (pid, c), v in zip(to_write, vectors)
        ])

    # chunks of this file that no longer exist (file got shorter)
    stale = list(ids_for_source(source) - set(ids))
    if stale:
        client.delete(COLLECTION, points_selector=models.PointIdsList(points=stale))

    manifest[source] = fhash
    _save_manifest(manifest)
    return {"new": new, "replaced": replaced,
            "unchanged": len(chunks) - new - replaced, "removed": len(stale)}


def delete_source(source):
    client.delete(COLLECTION, points_selector=models.FilterSelector(filter=source_filter(source)))
    m = _load_manifest()
    m.pop(source, None)
    _save_manifest(m)
