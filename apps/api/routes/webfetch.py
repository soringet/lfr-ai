import json
import os
import uuid
import redis
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from shared.job_status import mark_enqueued

router = APIRouter()

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

ALLOWED_SOURCES = {"arxiv", "osti"}


class WebFetchRequest(BaseModel):
    query: str = Field(..., description="Căutare pe sursele științifice (ex. arXiv/OSTI)")
    num_results: int = Field(3, ge=1, le=10)
    source: str = Field("arxiv", description="arxiv sau osti")
    ingest: bool = Field(True, description="Dacă upsertăm imediat în Qdrant")


@router.post("/web/fetch")
def web_fetch(req: WebFetchRequest):
    if req.source not in ALLOWED_SOURCES:
        raise HTTPException(
            status_code=400,
            detail=f"Sursa {req.source} nu este permisă. Alege dintre: {', '.join(sorted(ALLOWED_SOURCES))}",
        )
    payload = req.model_dump()
    job_id = uuid.uuid4().hex
    mark_enqueued(job_id, payload)
    rq.lpush("jobs:webfetch", json.dumps({"job_id": job_id, "payload": payload}))
    return {"enqueued": True, "job_id": job_id}
