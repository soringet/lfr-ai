import os, io, time, json, uuid, redis
import numpy as np
import pandas as pd
from shared.minio_utils import get_minio, ensure_bucket
from shared.job_status import mark_running, mark_done, mark_error
from shared.job_log import append as log

REDIS_URL = os.getenv("REDIS_URL","redis://redis:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

IN_BUCKET = os.getenv("MINIO_BUCKET_PROCESSED","processed")
OUT_BUCKET = os.getenv("MINIO_BUCKET_SYNTH","synthetic")
IN_OBJECT = os.getenv("SYNTH_INPUT_OBJECT","tables/lfr_parameters.csv")

def load_df():
    m = get_minio()
    obj = m.get_object(IN_BUCKET, IN_OBJECT).read()
    return pd.read_csv(io.BytesIO(obj))

def gaussian_synth(df: pd.DataFrame, n: int) -> pd.DataFrame:
    num_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    if len(num_cols) == 0:
        raise RuntimeError("No numeric columns to synthesize.")
    mu = df[num_cols].mean().values
    cov = np.cov(df[num_cols].dropna().values.T)
    synth_num = np.random.multivariate_normal(mu, cov, size=n)
    out = pd.DataFrame(synth_num, columns=num_cols)
    # păstrează coloane non-numerice ca modă
    for c in df.columns:
        if c not in num_cols:
            out[c] = df[c].mode().iloc[0] if not df[c].mode().empty else ""
    return out

def main():
    print("SynthData worker started.")
    while True:
        job = rq.brpop("jobs:synthdata", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body); job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            cfg = j.get("payload",{}) or {}
            n = int(cfg.get("rows", 2000))
            log(job_id, f"synth: start rows={n}")
            df = load_df()
            out = gaussian_synth(df, n)
            m = get_minio(); ensure_bucket(m, OUT_BUCKET)
            key = f"tables/lfr_parameters_synthetic_{uuid.uuid4().hex[:8]}.csv"
            buf = io.BytesIO(); out.to_csv(buf, index=False); buf.seek(0)
            m.put_object(OUT_BUCKET, key, buf, length=len(buf.getvalue()), content_type="text/csv")
            log(job_id, f"synth: done -> {OUT_BUCKET}/{key} rows={len(out)}")
            mark_done(job_id, {"bucket": OUT_BUCKET, "object": key, "rows": len(out)})
        except Exception as e:
            mark_error(job_id, str(e))
            print("[SYNTH ERR]", e)

if __name__ == "__main__":
    main()
