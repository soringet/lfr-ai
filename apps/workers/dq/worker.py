import os, time, json, io
import redis
import pandas as pd
import numpy as np
from scipy.stats import ks_2samp
from shared.minio_utils import get_minio
from shared.job_status import mark_running, mark_done, mark_error

REDIS_URL = os.getenv("REDIS_URL","redis://redis:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

BUCKET_SYNTH = os.getenv("MINIO_BUCKET_SYNTH","synthetic")
BUCKET_PROCESSED = os.getenv("MINIO_BUCKET_PROCESSED","processed")

def load_csv(minio, bucket: str, object_name: str) -> pd.DataFrame:
    data = minio.get_object(bucket, object_name).read()
    return pd.read_csv(io.BytesIO(data))

def numeric_cols(df: pd.DataFrame):
    return [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]

def ks_report(ref: pd.Series, syn: pd.Series):
    ref = ref.dropna(); syn = syn.dropna()
    if len(ref) < 10 or len(syn) < 10:
        return {"ks_stat": None, "p_value": None}
    stat, p = ks_2samp(ref.values, syn.values)
    return {"ks_stat": float(stat), "p_value": float(p)}

def corr_preservation(ref_df: pd.DataFrame, syn_df: pd.DataFrame):
    cols = list(set(numeric_cols(ref_df)) & set(numeric_cols(syn_df)))
    if len(cols) < 2:
        return {"ref_mean_corr": None, "syn_mean_corr": None, "delta": None}
    ref_corr = np.nanmean(np.abs(np.corrcoef(ref_df[cols].dropna().values, rowvar=False)))
    syn_corr = np.nanmean(np.abs(np.corrcoef(syn_df[cols].dropna().values, rowvar=False)))
    return {"ref_mean_corr": float(ref_corr), "syn_mean_corr": float(syn_corr), "delta": float(abs(ref_corr - syn_corr))}

def evaluate(reference_object: str, synthetic_object: str) -> dict:
    m = get_minio()
    ref_df = load_csv(m, BUCKET_PROCESSED, reference_object)
    syn_df = load_csv(m, BUCKET_SYNTH, synthetic_object)
    cols = list(set(numeric_cols(ref_df)) & set(numeric_cols(syn_df)))
    ks_results = {c: ks_report(ref_df[c], syn_df[c]) for c in cols}
    corr = corr_preservation(ref_df, syn_df)
    valid_cols = [c for c, r in ks_results.items() if r["p_value"] is not None and r["p_value"] > 0.05]
    accept = (len(valid_cols) >= max(1, int(0.7 * len(cols)))) and (corr["delta"] is not None and corr["delta"] < 0.1)
    return {
        "columns": cols,
        "ks_results": ks_results,
        "correlation": corr,
        "accept": bool(accept),
        "summary": {"valid_ks_columns": len(valid_cols), "total_numeric_columns": len(cols)}
    }

def main():
    print("DQ worker started.")
    while True:
        job = rq.brpop("jobs:dq", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body)
        job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            ref = j["payload"]["reference_object"]
            syn = j["payload"]["synthetic_object"]
            report = evaluate(ref, syn)
            mark_done(job_id, report)
            print(f"[DQ OK] {job_id} -> accept={report['accept']}")
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[DQ ERR] {job_id}: {e}")

if __name__ == "__main__":
    main()
