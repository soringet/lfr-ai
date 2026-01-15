import os, time, json, io, re, yaml
import redis
import pandas as pd
import numpy as np
import pathlib
from bs4 import BeautifulSoup
from shared.minio_utils import get_minio, ensure_bucket, list_objects, get_object_bytes, put_bytes
from shared.job_status import mark_running, mark_done, mark_error

REDIS_URL = os.getenv("REDIS_URL","redis://redis:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

CFG_PATH = os.getenv(
    "NORMALIZATION_CFG",
    str(pathlib.Path(__file__).resolve().parents[3] / "configs" / "normalization" / "schema_map.yaml")
)
BUCKET_PROCESSED = os.getenv("MINIO_BUCKET_PROCESSED","processed")
BUCKET_RAW = os.getenv("MINIO_BUCKET_RAW","raw")

def load_yaml(p: str):
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def detect_tables_from_text(txt: str):
    tables = []
    blocks = re.split(r"\n\s*\n", txt)
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 3:
            continue
        hits = 0
        parsed = []
        for ln in lines:
            parts = re.split(r"[;,]|\s{2,}", ln)
            parts = [p.strip() for p in parts if p.strip()]
            if len(parts) >= 3:
                hits += 1
            parsed.append(parts)
        if hits >= 2:
            maxlen = max(len(r) for r in parsed)
            parsed = [r + [""]*(maxlen - len(r)) for r in parsed]
            df = pd.DataFrame(parsed)
            if any(not is_number(x) for x in df.iloc[0].tolist()):
                df.columns = normalize_header(df.iloc[0].tolist())
                df = df.iloc[1:].reset_index(drop=True)
            tables.append(df)
    return tables

def is_number(x):
    try:
        float(str(x).replace(",","."))
        return True
    except Exception:
        return False

def normalize_header(cols):
    return [re.sub(r"[^a-zA-Z0-9_]+","_", str(c)).strip("_").lower() for c in cols]

def text_to_tables(txt_bytes: bytes):
    txt = txt_bytes.decode("utf-8", errors="ignore")
    return detect_tables_from_text(txt)

def apply_schema(df: pd.DataFrame, cfg: dict) -> pd.DataFrame | None:
    colmap = {}
    for std, aliases in cfg["columns"].items():
        if std in df.columns:
            continue
        found = None
        for a in aliases:
            for c in df.columns:
                if c.lower() == a.lower():
                    found = c
                    break
            if found:
                break
        if found:
            df = df.rename(columns={found: std})

    keep = [c for c in cfg["columns"].keys() if c in df.columns]
    df2 = df[keep].copy()

    for c in ["core_temp_C","flow_velocity_m_s","power_MW"]:
        if c in df2.columns:
            df2[c] = pd.to_numeric(df2[c].astype(str).str.replace(",",".", regex=False), errors="coerce")

    for k, v in (cfg.get("defaults") or {}).items():
        if k not in df2.columns:
            df2[k] = v
        df2[k] = df2[k].fillna(v)

    for col, (lo, hi) in (cfg.get("rules",{}).get("bounds") or {}).items():
        if col in df2.columns:
            df2[col] = df2[col].clip(lo, hi)

    must = cfg.get("rules",{}).get("drop_if_missing_any",[])
    if must:
        df2 = df2.dropna(subset=[c for c in must if c in df2.columns])

    if "run_id" not in df2.columns:
        df2["run_id"] = np.arange(len(df2)) + int(time.time())

    order = [c for c in ["run_id","core_temp_C","flow_velocity_m_s","power_MW","material"] if c in df2.columns]
    order += [c for c in df2.columns if c not in order]
    df2 = df2[order].reset_index(drop=True)

    return df2 if len(df2) else None

def merge_into_minio(df: pd.DataFrame, out_bucket: str, out_object: str):
    m = get_minio()
    ensure_bucket(m, out_bucket)
    try:
        existing = m.get_object(out_bucket, out_object).read()
        old = pd.read_csv(io.BytesIO(existing))
        merged = pd.concat([old, df], ignore_index=True)
        if "run_id" in merged.columns:
            merged = merged.drop_duplicates(subset=["run_id"], keep="last")
        buf = io.BytesIO(); merged.to_csv(buf, index=False); buf.seek(0)
        m.put_object(out_bucket, out_object, buf, length=len(buf.getvalue()), content_type="text/csv")
    except Exception:
        buf = io.BytesIO(); df.to_csv(buf, index=False); buf.seek(0)
        m.put_object(out_bucket, out_object, buf, length=len(buf.getvalue()), content_type="text/csv")

def process_all():
    cfg = load_yaml(CFG_PATH)
    out_bucket = os.getenv("MINIO_BUCKET_PROCESSED","processed")
    out_object = os.path.expandvars(cfg["output_object"])
    for obj in list_objects(BUCKET_RAW, "text/"):
        try:
            data = get_object_bytes(BUCKET_RAW, obj.object_name)
            tables = text_to_tables(data)
            for tdf in tables:
                tdf.columns = normalize_header(list(tdf.columns))
                ndf = apply_schema(tdf, cfg)
                if ndf is not None:
                    merge_into_minio(ndf, cfg.get("output_bucket", out_bucket), out_object)
        except Exception as e:
            print("normalize error on", obj.object_name, e)
    return {"normalized_to": out_object}

def main():
    print("Normalization worker started.")
    last_run = 0
    while True:
        if time.time() - last_run > 60:
            try:
                res = process_all()
                print("[NORMALIZATION SWEEP]", res)
            except Exception as e:
                print("Normalization sweep error:", e)
            last_run = time.time()
        job = rq.brpop("jobs:normalization", timeout=5)
        if not job:
            continue
        _, body = job
        j = json.loads(body)
        job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            res = process_all()
            mark_done(job_id, res)
            print(f"[NORMALIZATION OK] {job_id}")
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[NORMALIZATION ERR] {job_id}: {e}")

if __name__ == "__main__":
    main()
