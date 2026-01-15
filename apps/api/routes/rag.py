import json
import os
import time
import uuid
from dotenv import load_dotenv

load_dotenv()

import redis
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from shared.job_status import mark_enqueued

router = APIRouter()

from shared.config import REDIS_URL, RAG_SYNC_TIMEOUT as SYNC_TIMEOUT
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

POLL_INTERVAL = float(os.getenv("RAG_SYNC_POLL_INTERVAL", "0.4"))


class RagQuery(BaseModel):
    query: str
    top_k: int = 6
    reranker: bool = True


def _status_key(job_id: str) -> str:
    return f"jobs:status:{job_id}"


def _read_status(job_id: str):
    raw = rq.get(_status_key(job_id))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _wait_for_result(job_id: str):
    deadline = time.time() + SYNC_TIMEOUT
    # Also check file system as fallback/primary
    file_path = f"jobs_data/{job_id}.json"
    
    while time.time() < deadline:
        # Check file
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data.get("result")
            except Exception:
                pass

        # Check Redis (fallback)
        data = _read_status(job_id)
        if data:
            status = data.get("status")
            if status == "done":
                return data.get("result")
            if status == "error":
                raise HTTPException(status_code=500, detail=data.get("error", "RAG job failed"))
        
        time.sleep(POLL_INTERVAL)
    return None


@router.post("/rag/query")
def rag_query(q: RagQuery):
    job_id = uuid.uuid4().hex
    payload = q.model_dump()
    mark_enqueued(job_id, payload)
    rq.lpush("jobs:rag", json.dumps({"job_id": job_id, "payload": payload}))
    result = _wait_for_result(job_id)
    if result is None:
        return {"enqueued": True, "job_id": job_id}
    if isinstance(result, dict):
        return {**result, "job_id": job_id}
    return {"job_id": job_id, "result": result}
