import os
import requests
from typing import List, Dict, Any
import uuid

from shared.config import QDRANT_URL
COLLECTION = os.getenv("QDRANT_COLLECTION", "lfr_docs_v1")

def create_collection_if_missing(dim: int = 768):
    schema = {
        "vectors": {"size": dim, "distance": "Cosine"}
    }
    r = requests.put(f"{QDRANT_URL}/collections/{COLLECTION}", json=schema, timeout=60)
    if r.status_code not in (200, 409):
        raise RuntimeError(f"Qdrant error: {r.text}")

def upsert_points(vectors: List[List[float]], payloads: List[Dict[str, Any]], ids: List[str] | None = None):
    points = []
    for i, v in enumerate(vectors):
        pid = ids[i] if ids else uuid.uuid4().hex
        point = {"id": pid, "vector": v, "payload": payloads[i]}
        points.append(point)
    r = requests.put(f"{QDRANT_URL}/collections/{COLLECTION}/points", json={"points": points}, timeout=30)
    try:
        r.raise_for_status()
    except requests.HTTPError as err:
        raise RuntimeError(f"Qdrant upsert failed ({r.status_code}): {r.text}") from err

def search(query_vector: List[float], top_k: int = 8, filter_payload: Dict[str, Any] | None = None):
    body = {"vector": query_vector, "limit": top_k, "with_payload": True}
    if filter_payload:
        body["filter"] = {"must": [{"key": k, "match": {"value": v}} for k, v in filter_payload.items()]}
    r = requests.post(f"{QDRANT_URL}/collections/{COLLECTION}/points/search", json=body, timeout=30)
    r.raise_for_status()
    return r.json().get("result", [])

