import os, time, json, io, yaml, redis
import pandas as pd
import numpy as np
from shared.minio_utils import get_minio, ensure_bucket
from shared.job_status import mark_running, mark_done, mark_error
try:
    from shared.job_log import append as log
except Exception:
    def log(job_id, msg): print(f"[LOG {job_id}] {msg}")

REDIS_URL = os.getenv("REDIS_URL","redis://redis:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

BUCKET_PROCESSED = os.getenv("MINIO_BUCKET_PROCESSED","processed")
CFG_DEFAULT = "/app/configs/eval/eval.yaml"

def load_yaml(p: str):
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def load_csv_or_default(m, bucket: str, key: str, default_rows: list[dict]) -> pd.DataFrame:
    try:
        data = m.get_object(bucket, key).read()
        return pd.read_csv(io.BytesIO(data))
    except Exception:
        return pd.DataFrame(default_rows)

def compute_hit_mrr(df_pairs: pd.DataFrame, df_results: pd.DataFrame, k: int = 5):
    """
    df_pairs: columns [qid, docid, label]   (label=1 if relevant)
    df_results: columns [qid, docid, rank]  (rank starting at 1)
    """
    # keep only top-k
    dfk = df_results[df_results["rank"] <= k]
    # join relevance
    j = dfk.merge(df_pairs, on=["qid","docid"], how="left").fillna({"label":0})
    # hit@k: at least one relevant in top-k
    hits = j.groupby("qid")["label"].max()
    hit_at_k = float(hits.mean())

    # MRR: 1/rank of first relevant
    j["is_rel"] = j["label"] > 0
    j_rel = j[j["is_rel"]]
    first_rel = j_rel.groupby("qid")["rank"].min()
    mrr = float((1.0 / first_rel).mean()) if len(first_rel) else 0.0
    return {"hit@k": hit_at_k, "mrr": mrr}

def compute_qa_exact(df_qa: pd.DataFrame, df_pred: pd.DataFrame):
    """
    df_qa:   [qid, question, answer]
    df_pred: [qid, prediction]
    Exact match (casefold+strip); simple baseline.
    """
    m = df_qa.merge(df_pred, on="qid", how="left")
    def norm(x): 
        return str(x).strip().casefold()
    exact = (m["answer"].map(norm) == m["prediction"].map(norm)).mean()
    return {"exact_match": float(exact)}

def run_eval(cfg_path: str):
    cfg = load_yaml(cfg_path)
    m = get_minio()
    ensure_bucket(m, BUCKET_PROCESSED)

    # --- RAG ranking eval ---
    pairs_key = cfg.get("pairs_key","eval/rag/pairs.csv")
    results_key = cfg.get("results_key","eval/rag/results.csv")
    k = int(cfg.get("k", 5))

    df_pairs = load_csv_or_default(
        m, BUCKET_PROCESSED, pairs_key,
        default_rows=[
            {"qid":1,"docid":"d1","label":1},
            {"qid":1,"docid":"d2","label":0},
            {"qid":2,"docid":"d3","label":1},
            {"qid":2,"docid":"d4","label":0},
        ]
    )
    df_results = load_csv_or_default(
        m, BUCKET_PROCESSED, results_key,
        default_rows=[
            {"qid":1,"docid":"d1","rank":1},
            {"qid":1,"docid":"d2","rank":2},
            {"qid":2,"docid":"d4","rank":1},
            {"qid":2,"docid":"d3","rank":2},
        ]
    )
    rag_metrics = compute_hit_mrr(df_pairs, df_results, k=k)

    # --- QA exact-match eval ---
    qa_key = cfg.get("qa_key","eval/qa/qa.csv")
    pred_key = cfg.get("pred_key","eval/qa/pred.csv")
    df_qa = load_csv_or_default(
        m, BUCKET_PROCESSED, qa_key,
        default_rows=[
            {"qid":1,"question":"What coolant?","answer":"lead"},
            {"qid":2,"question":"What reactor?","answer":"LFR"},
        ]
    )
    df_pred = load_csv_or_default(
        m, BUCKET_PROCESSED, pred_key,
        default_rows=[
            {"qid":1,"prediction":"Lead"},
            {"qid":2,"prediction":"lfr"},
        ]
    )
    qa_metrics = compute_qa_exact(df_qa, df_pred)

    out = {
        "rag": rag_metrics,
        "qa": qa_metrics,
        "k": k,
        "pairs_key": pairs_key,
        "results_key": results_key,
        "qa_key": qa_key,
        "pred_key": pred_key,
        "ts": int(time.time()),
    }

    # save metrics json
    b = io.BytesIO(json.dumps(out, indent=2).encode())
    out_key = f"eval/reports/metrics_{int(time.time())}.json"
    m.put_object(BUCKET_PROCESSED, out_key, b, length=len(b.getvalue()), content_type="application/json")
    return {"report_object": out_key, **out}

def main():
    print("Eval worker started.")
    while True:
        job = rq.brpop("jobs:eval", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body); job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            log(job_id, "eval: loading config and inputs")
            cfg_path = j["payload"].get("config_path", CFG_DEFAULT)
            res = run_eval(cfg_path)
            log(job_id, f"eval: finished -> {res['report_object']}")
            mark_done(job_id, res)
            print(f"[EVAL OK] {job_id} -> {res['report_object']}")
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[EVAL ERR] {job_id}: {e}")

if __name__ == "__main__":
    main()
