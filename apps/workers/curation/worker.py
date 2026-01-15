import os, time, json, io, uuid, yaml, re
import redis
from typing import List, Dict, Iterable
import pandas as pd
from shared.minio_utils import get_minio, list_objects
from shared.job_status import mark_running, mark_done, mark_error

REDIS_URL = os.getenv("REDIS_URL","redis://redis:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

CFG_DEFAULT = "/app/configs/curation/curation.yaml"

def load_yaml(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def iter_text_docs(minio, bucket: str, prefix: str, limit: int):
    count = 0
    for obj in list_objects(bucket, prefix):
        if not obj.object_name.endswith(".txt"):
            continue
        if count >= limit: break
        body = minio.get_object(bucket, obj.object_name).read().decode("utf-8", errors="ignore")
        yield {"name": obj.object_name, "text": body}
        count += 1

def split_paragraphs(text: str, min_chars: int, max_chars: int) -> List[str]:
    paras = re.split(r"\n{2,}", text)
    out = []
    for p in paras:
        p = p.strip()
        if len(p) >= min_chars and len(p) <= max_chars:
            out.append(p)
    return out

def make_questions_from_paragraph(paragraph: str, k: int) -> List[Dict[str, str]]:
    base = paragraph.strip().split(".")[0][:140].strip()
    base = re.sub(r"\s+", " ", base)
    qs = []
    templates = [
        f"Explain: {base}",
        "What are the key parameters and their roles?",
        "What are the safety implications and constraints?",
        "Which materials and operating ranges are relevant?",
        "Summarize the main findings and cite sources."
    ]
    for t in templates[:k]:
        qs.append({"question": t})
    return qs

def answer_from_paragraph(paragraph: str) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", paragraph) if s.strip()]
    if not sentences:
        return paragraph[:400]
    return " ".join(sentences[:3])

def extract_citation(paragraph: str, max_chars: int, min_chars: int) -> str | None:
    p = paragraph.strip()
    if len(p) < min_chars:
        return None
    return p[:max_chars]

def table_qa_from_df(df: pd.DataFrame, k: int) -> List[Dict[str, str]]:
    out = []
    numeric_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    if not numeric_cols:
        return out
    qs = [
        "Summarize relationships between numeric parameters in the table.",
        "Which parameter ranges dominate operational regimes?",
        "How do power_MW and flow_velocity_m_s affect estimated flux conceptually?",
        "Identify likely outliers and suggest bounds.",
        "What experimental configurations should be sampled next?"
    ]
    for q in qs[:k]:
        out.append({"question": q, "answer": "Use table statistics to justify the reasoning.", "source": "processed/tables/lfr_parameters.csv"})
    return out

def generate_instruct(minio, cfg: dict) -> str:
    text_bucket = os.path.expandvars(cfg["input"]["text_bucket"])
    text_prefix = cfg["input"]["text_prefix"]
    tables_bucket = os.path.expandvars(cfg["input"]["tables_bucket"])
    tables_object = cfg["input"]["tables_object"]
    out_bucket = os.path.expandvars(cfg["output"]["bucket"])
    out_prefix = cfg["output"]["prefix"]
    domain = cfg.get("metadata", {}).get("domain", "lfr")

    max_docs = int(cfg["curation"]["max_docs"])
    k_per_doc = int(cfg["curation"]["max_questions_per_doc"])
    min_chars = int(cfg["curation"]["min_paragraph_chars"])
    max_chars = int(cfg["curation"]["max_paragraph_chars"])
    do_table = bool(cfg["curation"].get("table_qa", True))
    table_questions = int(cfg["curation"].get("table_questions", 5))
    do_cites = bool(cfg["curation"].get("extract_citations", True))
    cite_span = int(cfg["curation"].get("citation_span_chars", 240))
    min_quote = int(cfg["curation"].get("min_quote_chars", 60))

    rows = []

    for doc in iter_text_docs(minio, text_bucket, text_prefix, max_docs):
        paras = split_paragraphs(doc["text"], min_chars, max_chars)
        take = min(k_per_doc, len(paras))
        for p in paras[:take]:
            qs = make_questions_from_paragraph(p, k=1)
            quote = extract_citation(p, cite_span, min_quote) if do_cites else None
            for q in qs:
                rows.append({
                    "instruction": q["question"],
                    "input": "",
                    "output": answer_from_paragraph(p),
                    "meta": {
                        "domain": domain,
                        "source": doc["name"],
                        "quote": quote
                    }
                })

    if do_table:
        try:
            data = minio.get_object(tables_bucket, tables_object).read()
            df = pd.read_csv(io.BytesIO(data))
            for item in table_qa_from_df(df, table_questions):
                rows.append({
                    "instruction": item["question"],
                    "input": "",
                    "output": item["answer"],
                    "meta": {"domain": domain, "source": item["source"], "quote": None}
                })
        except Exception as e:
            print("table qa skipped:", e)

    # deduplicate by instruction+source
    seen = set()
    final = []
    for r in rows:
        key = (r["instruction"], r["meta"]["source"])
        if key in seen: continue
        seen.add(key); final.append(r)

    fname = f"{out_prefix}instruct_{uuid.uuid4().hex}.jsonl"
    buf = io.BytesIO()
    for r in final:
        buf.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
    buf.seek(0)
    minio.put_object(out_bucket, fname, buf, length=len(buf.getvalue()), content_type="application/jsonl")
    return f"{out_bucket}/{fname}", len(final)

def main():
    print("Curation worker v2 started.")
    while True:
        job = rq.brpop("jobs:curation", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body)
        job_id = j.get("job_id", "?")
        try:
            mark_running(job_id)
            cfg_path = j["payload"].get("config_path", CFG_DEFAULT)
            cfg = load_yaml(cfg_path)
            m = get_minio()
            out_ref, n = generate_instruct(m, cfg)
            mark_done(job_id, {"output": out_ref, "records": n})
            print(f"[CURATION OK] {job_id} -> {out_ref} ({n} records)")
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[CURATION ERR] {job_id}: {e}")

if __name__ == "__main__":
    main()
