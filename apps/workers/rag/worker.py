import os, time, json, re
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

import redis
import numpy as np
from sentence_transformers import SentenceTransformer, CrossEncoder
from shared.vectorstore import create_collection_if_missing, upsert_points, search
from shared.minio_utils import get_minio
from shared.job_status import mark_running, mark_done, mark_error
from shared.job_log import append as log

from shared.config import REDIS_URL, EMBED_MODEL as CONF_EMBED_MODEL, RERANK_MODEL as CONF_RERANK_MODEL, MINIO_BUCKET_PROCESSED
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

EMBED_MODEL = os.getenv("EMBED_MODEL", CONF_EMBED_MODEL)
RERANK_MODEL = os.getenv("RERANK_MODEL", CONF_RERANK_MODEL)
TOP_K = int(os.getenv("RAG_TOPK","8"))
RERANK_TOP_K = int(os.getenv("RERANK_TOPK","5"))

embedder = SentenceTransformer(EMBED_MODEL)
reranker = CrossEncoder(RERANK_MODEL)
create_collection_if_missing(dim=embedder.get_sentence_embedding_dimension())

minio = get_minio()
bucket = MINIO_BUCKET_PROCESSED

def index_new_texts():
    # Scan all text files in the bucket (including 'text/' and 'web/')
    objects = minio.list_objects(bucket, prefix=None, recursive=True)
    batch_texts, metas = [], []
    count = 0
    batch_ids = []
    for obj in objects:
        data = minio.get_object(bucket, obj.object_name).read()
        txt = data.decode("utf-8", errors="ignore")
        batch_texts.append(txt[:5000])
        metas.append({"source": obj.object_name, "year": None, "domain":"lfr", "quality_score": 0.5})
        # Generate deterministic ID based on filename and chunk index (0)
        import hashlib
        doc_id = hashlib.md5(f"{obj.object_name}_0".encode()).hexdigest()
        batch_ids.append(doc_id)
        
        if len(batch_texts) == 8:
            vecs = embedder.encode(batch_texts).tolist()
            upsert_points(vecs, metas, ids=batch_ids)
            count += len(batch_texts)
            batch_texts, metas, batch_ids = [], [], []
    if batch_texts:
        vecs = embedder.encode(batch_texts).tolist()
        upsert_points(vecs, metas, ids=batch_ids)
        count += len(batch_texts)
    return {"indexed": count}

def fetch_text(source_key: str) -> str:
    if source_key == "sample":
         return "This is a sample document content used for testing purposes."
    try:
        return minio.get_object(bucket, source_key).read().decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"WARN: Could not fetch text for key '{source_key}' from bucket '{bucket}': {e}", flush=True)
        return ""

def best_snippet(query: str, text: str, radius: int = 100) -> str:
    q = re.escape(query.strip().split()[0]) if query.strip() else ""
    if not q:
        return text[:200]
    m = re.search(q, text, flags=re.IGNORECASE)
    if not m:
        return text[:200]
    i = m.start()
    a = max(0, i - radius)
    b = min(len(text), i + radius)
    return text[a:b].replace("\n"," ")

import openai

# Load OpenAI API key if provided
OPENAI_KEY = os.getenv("OPENAI_API_KEY")
if OPENAI_KEY:
    openai.api_key = OPENAI_KEY
    # Use model from env or default to a suitable OpenAI model
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
else:
    OPENAI_MODEL = None
    print("WARN: No OpenAI API key found. RAG will be retrieval-only.")

def generate_answer(query: str, hits: list) -> str:
    if not OPENAI_MODEL:
        return "No LLM configured. Retrieved documents below."
    try:
        # Build context string
        context = "\n\n".join([f"Source ({h.get('title','')}): {h.get('quote','')}..." for h in hits])
        prompt = f"You are an expert on Lead-Cooled Fast Reactors (LFR).\nBased strictly on the following context, answer the user's question. If the answer is not in the context, say so.\n\nContext:\n{context}\n\nQuestion: {query}\nAnswer:"
        
        response = openai.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.0,
            max_tokens=500
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"ERROR: OpenAI generation failed: {e}", flush=True)
        return f"Error generating answer: {e}"

def answer_query(q: str, top_k: int = TOP_K, rerank_top_k: int = RERANK_TOP_K, job_id: str = "?"):
    qvec = embedder.encode([q])[0].tolist()
    hits = search(qvec, top_k=top_k)
    pairs, docs = [], []
    for h in hits:
        payload = h.get("payload") or {}
        src = payload.get("source")
        if not src:
            continue
        print(f"DEBUG: Processing hit payload keys: {list(payload.keys())}", flush=True)
        txt = fetch_text(src)
        pairs.append([q, txt[:4000]])
        docs.append({"source": src, "pre_score": h.get("score", 0.0), "text": txt, "payload": payload})
    if not pairs:
        return {"answer": "No relevant documents found.", "hits": []}
    log(job_id, f"RAG: reranking {len(pairs)} candidates")
    scores = reranker.predict(pairs).tolist()
    ranked = sorted(
        [{"source": d["source"], "pre_score": d["pre_score"], "rerank_score": s,
          "url": d["payload"].get("url"), "title": d["payload"].get("title"),
          "quote": best_snippet(q, d["text"], 300)} for d, s in zip(docs, scores)],
        key=lambda x: x["rerank_score"], reverse=True
    )
    
    # Deduplicate by URL or Title
    seen = set()
    unique_ranked = []
    for item in ranked:
        k = item.get("url") or item.get("title") or item.get("source")
        if k and k not in seen:
            seen.add(k)
            unique_ranked.append(item)
    
    final_hits = unique_ranked[:rerank_top_k]
    
    # Generate Answer
    answer_text = generate_answer(q, final_hits)
    
    return {"answer": answer_text, "hits": final_hits}
def main():
    print("RAG worker (with reranker + quotes) started.", flush=True)
    last_index = 0
    while True:
        # if time.time() - last_index > 60:
        #     try:
        #         res = index_new_texts()
        #         print("[RAG INDEX]", res, flush=True)
        #         pass
        #     except Exception as e:
        #         import traceback
        #         traceback.print_exc()
        #         print("Index error:", e, flush=True)
        #     last_index = time.time()
        job = rq.brpop("jobs:rag", timeout=5)
        if not job:
            continue
        _, body = job
        j = json.loads(body)
        job_id = j.get("job_id","?")
        try:
            print(f"DEBUG: Processing job {job_id}", flush=True)
            mark_running(job_id)
            payload = j.get("payload") or {}
            print(f"DEBUG: Payload: {payload}", flush=True)
            res = answer_query(payload.get("query",""), payload.get("top_k", TOP_K), job_id=job_id)
            mark_done(job_id, res)
            
            # FILE SYSTEM FALLBACK
            try:
                os.makedirs("jobs_data", exist_ok=True)
                with open(f"jobs_data/{job_id}.json", "w", encoding="utf-8") as f:
                    json.dump({"result": res, "status": "done", "job_id": job_id}, f)
            except Exception as e:
                print(f"WARN: Could not write job file: {e}", flush=True)

            print(f"[RAG OK] {job_id} -> Answer generated", flush=True)
        except Exception as e:
            import traceback
            traceback.print_exc()
            mark_error(job_id, str(e))
            print(f"[RAG ERR] {job_id}: {e}", flush=True)

if __name__ == "__main__":
    main()
