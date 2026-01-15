import os, json, time, redis
from typing import Any, Dict

from shared.config import REDIS_URL
_r = redis.Redis.from_url(REDIS_URL)

def _key(job_id: str) -> str:
    return f"jobs:status:{job_id}"

def mark_enqueued(job_id: str, payload: Dict[str, Any]):
    now = int(time.time())
    data = {
        "job_id": job_id,
        "status": "enqueued",
        "payload": payload,
        "ts_enqueued": now
    }
    _r.set(_key(job_id), json.dumps(data))
    _r.lpush("jobs:recent", job_id)
    _r.ltrim("jobs:recent", 0, 199)

def mark_running(job_id: str):
    now = int(time.time())
    raw = _r.get(_key(job_id))
    base = json.loads(raw) if raw else {"job_id": job_id}
    base["status"] = "running"
    base["ts_started"] = now
    _r.set(_key(job_id), json.dumps(base))

def mark_done(job_id: str, result: Dict[str, Any] | None = None):
    now = int(time.time())
    raw = _r.get(_key(job_id))
    base = json.loads(raw) if raw else {"job_id": job_id}
    base["status"] = "done"
    base["ts_done"] = now
    if result is not None:
        base["result"] = result
    _r.set(_key(job_id), json.dumps(base))

def mark_error(job_id: str, error_msg: str):
    now = int(time.time())
    raw = _r.get(_key(job_id))
    base = json.loads(raw) if raw else {"job_id": job_id}
    base["status"] = "error"
    base["ts_error"] = now
    base["error"] = error_msg
    _r.set(_key(job_id), json.dumps(base))
