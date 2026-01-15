# app.py
import os, json, uuid, time
from fastapi import FastAPI, Body, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import redis
import httpx
from starlette.responses import PlainTextResponse
from apps.api.routes import webfetch as webfetch_routes
from shared.config import REDIS_URL, MINIO_BUCKET_SIMS

# ---- importuri interne (fără prefix 'apps.') ----
# Routere opționale: dacă lipsesc, nu blocăm pornirea API-ului.
try:
    from apps.api.routes import rag as rag_routes  # necesită routes/rag.py cu `router = APIRouter()`
except Exception as e:
    print(f"ERROR: Could not import RAG routes: {e}")
    rag_routes = None

try:
    from apps.api.routes import webfetch as webfetch_routes  # necesită routes/webfetch.py cu `router = APIRouter()`
except Exception:
    webfetch_routes = None

try:
    from apps.api.routes import embed as embed_routes  # necesită routes/embed.py cu `router = APIRouter()`
except Exception:
    embed_routes = None

# Utilitare de job (log/status)
try:
    from shared.job_status import mark_enqueued
except Exception:
    def mark_enqueued(job_id: str, payload: dict):
        # fallback pentru dev ca să nu cadă importul
        pass

try:
    from shared.job_log import read as read_log
except Exception:
    def read_log(job_id: str, start: int = 0, stop: int = -1):
        return []

try:
    from shared.minio_utils import get_minio
except Exception:
    def get_minio():
        raise RuntimeError("minio utils unavailable")

# ---- FastAPI app ----
app = FastAPI(title="LFR-AI Gateway", version="0.2.2")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---- Redis ----
rq = redis.Redis.from_url(REDIS_URL)
SERVING_URL = os.getenv("SERVING_URL", "http://serving:9090")

# ---------- Models ----------
class IngestRequest(BaseModel):
    source: str
    url: str

# ---------- Helpers ----------
def enqueue(queue: str, payload: dict) -> str:
    # Use hex to avoid colons which break Windows filenames
    job_id = f"{queue}_{uuid.uuid4().hex}"
    mark_enqueued(job_id, payload)
    rq.lpush(f"jobs:{queue}", json.dumps({"job_id": job_id, "payload": payload}))
    return job_id

# ---------- Health ----------
@app.get("/health")
def health():
    return {"ok": True, "ts": int(time.time())}

# ---------- Core endpoints ----------
@app.post("/ingest/start")
def ingest_start(req: IngestRequest):
    job_id = enqueue("ingestion", {"source": req.source, "url": req.url})
    return {"enqueued": True, "job_id": job_id}

# /rag/query este expus de routerul RAG (dacă există); nu-l redefinim aici.

@app.post("/training/start")
def training_start(config_path: str = Body(..., embed=True)):
    job_id = enqueue("training", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

@app.post("/simulation/submit")
def simulation_submit(config_path: str = Body(..., embed=True)):
    job_id = enqueue("simulation", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

@app.post("/synthdata/start")
def synthdata_start(config_path: str = Body(..., embed=True)):
    job_id = enqueue("synthdata", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

@app.post("/dq/start")
def dq_start(
    reference_object: str = Body(..., embed=True),
    synthetic_object: str = Body(..., embed=True),
):
    job_id = enqueue(
        "dq",
        {"reference_object": reference_object, "synthetic_object": synthetic_object},
    )
    return {"enqueued": True, "job_id": job_id}

@app.post("/normalization/start")
def normalization_start(config_path: str = Body("/app/configs/normalization/schema_map.yaml", embed=True)):
    job_id = enqueue("normalization", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

@app.post("/normalization/scan")
def normalization_scan_proxy():
    job_id = enqueue("normalization", {"config_path": "/app/configs/normalization/schema_map.yaml"})
    return {"enqueued": True, "job_id": job_id}

@app.post("/curation/start")
def curation_start(config_path: str = Body("/app/configs/curation/curation.yaml", embed=True)):
    job_id = enqueue("curation", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

# ---------- Job status ----------
@app.get("/jobs/{job_id}/status")
def job_status(job_id: str):
    raw = rq.get(f"jobs:status:{job_id}")
    if not raw:
        raise HTTPException(status_code=404, detail="job not found")
    return json.loads(raw)

@app.get("/jobs/{job_id}/log")
def job_log(job_id: str, start: int = 0, stop: int = -1):
    return read_log(job_id, start, stop)

@app.get("/jobs/recent")
def jobs_recent(limit: int = 25):
    ids = rq.lrange("jobs:recent", 0, max(0, limit - 1))
    out = []
    for jid in ids:
        key = jid.decode() if isinstance(jid, bytes) else jid
        raw = rq.get(f"jobs:status:{key}")
        if raw:
            out.append(json.loads(raw))
        else:
            out.append({"job_id": key, "status": "unknown"})
    return out

# ---------- Eval ----------
@app.post("/eval/rag/start")
def eval_rag_start(config_path: str = Body(..., embed=True)):
    job_id = enqueue("eval_rag", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

@app.post("/eval/model/start")
def eval_model_start(config_path: str = Body(..., embed=True)):
    job_id = enqueue("eval_model", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

@app.post("/eval/start")
def eval_start(config_path: str = Body("/app/configs/eval/eval.yaml", embed=True)):
    job_id = enqueue("eval", {"config_path": config_path})
    return {"enqueued": True, "job_id": job_id}

# ---------- Model serving proxy ----------
async def _proxy_post(path: str, payload: dict, timeout: float) -> dict:
    async with httpx.AsyncClient() as client:
        resp = await client.post(f"{SERVING_URL}{path}", json=payload, timeout=timeout)
    if resp.is_error:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)
    return resp.json()

async def _proxy_get(path: str, timeout: float) -> dict:
    async with httpx.AsyncClient() as client:
        resp = await client.get(f"{SERVING_URL}{path}", timeout=timeout)
    if resp.is_error:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)
    return resp.json()

@app.get("/serve/adapters")
async def serve_adapters():
    try:
        return await _proxy_get("/adapters", timeout=30.0)
    except Exception:
        m = get_minio()
        items = []
        for obj in m.list_objects(MINIO_SIMS, prefix="models/lora-v1/", recursive=True):
            if obj.object_name.endswith(".tar.gz"):
                items.append({
                    "bucket": MINIO_SIMS,
                    "object": obj.object_name,
                    "last_modified": obj.last_modified.isoformat() if getattr(obj, "last_modified", None) else None,
                    "size": obj.size
                })
        items.sort(key=lambda x: x["last_modified"] or "", reverse=True)
        return {"items": items}

@app.post("/serve/adapter/load")
async def serve_adapter_load(body: dict = Body(...)):
    return await _proxy_post("/adapter/load", body, timeout=120.0)

@app.post("/serve/generate")
async def serve_generate(body: dict = Body(...)):
    return await _proxy_post("/generate", body, timeout=600.0)

@app.get("/metrics/list")
def metrics_list(prefix: str = "openmc/campaign_v1/metrics/"):
    """
    List metrics objects in MinIO under sims/<prefix>
    """
    try:
        m = get_minio()
        items = []
        for o in m.list_objects(MINIO_SIMS, prefix=prefix, recursive=True):
            items.append({
                "key": o.object_name,
                "size": o.size,
                "last_modified": o.last_modified.isoformat() if o.last_modified else None
            })
        # newest first
        items.sort(key=lambda x: x["last_modified"] or "", reverse=True)
        return {"items": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/metrics/get")
def metrics_get(key: str = Query(..., description="Object key under sims/ bucket")):
    """
    Stream object bytes for UI preview.
    Only allows .csv and .json for safety.
    """
    try:
        if not (key.endswith(".csv") or key.endswith(".json")):
            raise HTTPException(status_code=400, detail="Only .csv and .json are allowed for preview")
        m = get_minio()
        obj = m.get_object(MINIO_SIMS, key)
        data = obj.read()
        ctype = "text/csv" if key.endswith(".csv") else "application/json"
        return Response(content=data, media_type=ctype)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/campaign/list")
def campaign_list(prefix: str = "openmc/campaign_v1/"):
    try:
        m = get_minio()
        items = []
        for o in m.list_objects(MINIO_SIMS, prefix=prefix, recursive=True):
            # listam doar CSV-urile de campanie generate de worker
            if "/campaign_" in o.object_name and o.object_name.endswith(".csv"):
                items.append({
                    "key": o.object_name,
                    "size": o.size,
                    "last_modified": o.last_modified.isoformat() if o.last_modified else None
                })
        items.sort(key=lambda x: x["last_modified"] or "", reverse=True)
        return {"items": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/campaign/get")
def campaign_get(key: str = Query(..., description="Campaign CSV key under sims/ bucket")):
    try:
        m = get_minio()
        obj = m.get_object(MINIO_SIMS, key)
        data = obj.read()
        return Response(content=data, media_type="text/csv")
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/metrics/summary/list")
def metrics_summary_list(prefix: str = "openmc/campaign_v1/metrics/"):
    try:
        m = get_minio()
        items = []
        for o in m.list_objects(MINIO_SIMS, prefix=prefix, recursive=True):
            if "/metrics/summary_join_" in o.object_name and o.object_name.endswith(".csv"):
                items.append({
                    "key": o.object_name,
                    "size": o.size,
                    "last_modified": o.last_modified.isoformat() if o.last_modified else None
                })
        items.sort(key=lambda x: x["last_modified"] or "", reverse=True)
        return {"items": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/metrics/summary/get")
def metrics_summary_get(key: str = Query(...)):
    try:
        m = get_minio()
        obj = m.get_object(MINIO_SIMS, key); data = obj.read()
        return Response(content=data, media_type="text/csv")
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/files/get")
def files_get(key: str = Query(..., description="Object key under processed/ bucket")):
    """
    Serve files from the processed bucket (e.g. source texts for RAG).
    """
    try:
        m = get_minio()
        bucket = os.getenv("MINIO_BUCKET_PROCESSED", "processed")
        obj = m.get_object(bucket, key)
        data = obj.read()
        # Guess content type
        ctype = "text/plain"
        if key.endswith(".pdf"): ctype = "application/pdf"
        elif key.endswith(".html"): ctype = "text/html"
        return Response(content=data, media_type=ctype)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

# ---------- Include routere externe (dacă există) ----------
if rag_routes and hasattr(rag_routes, "router"):
    app.include_router(rag_routes.router)

if webfetch_routes and hasattr(webfetch_routes, "router"):
    app.include_router(webfetch_routes.router)

if embed_routes and hasattr(embed_routes, "router"):
    app.include_router(embed_routes.router)
