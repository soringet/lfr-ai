import os, json, time, redis
from typing import Any

REDIS_URL = os.getenv("REDIS_URL","redis://localhost:6379")
_r = redis.Redis.from_url(REDIS_URL)

def _k(job_id: str) -> str:
    return f"jobs:log:{job_id}"

def append(job_id: str, msg: str):
    ts = int(time.time())
    _r.rpush(_k(job_id), json.dumps({"ts": ts, "msg": msg}))
    _r.ltrim(_k(job_id), -500, -1)  # keep last 500 lines

def read(job_id: str, start: int = 0, stop: int = -1):
    vals = _r.lrange(_k(job_id), start, stop)
    out = []
    for v in vals:
        try:
            out.append(json.loads(v))
        except Exception:
            out.append({"ts": None, "msg": v.decode() if isinstance(v, bytes) else str(v)})
    return out
