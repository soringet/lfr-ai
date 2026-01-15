import os, json, time, io, re, requests, redis
from typing import List, Dict, Any
from shared.job_status import mark_running, mark_done, mark_error
from shared.job_log import append as log

# OPTIONAL: dacă ai un generator de răspuns (API /llm/generate) — altfel returnăm doar top citări.
GEN_URL = os.getenv("LLM_GENERATE_URL", "")  # ex: http://api:8080/llm/generate

REDIS_URL = os.getenv("REDIS_URL","redis://redis:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

QDRANT_URL = os.getenv("QDRANT_URL","http://vectordb:6333")
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION","lfr_docs")
EMBED_URL = os.getenv("EMBED_URL","http://api:8080/embed")  # endpoint care returnează vector pt text

# Cross-encoder
CE_MODEL_NAME = os.getenv("RERANKER_MODEL","cross-encoder/ms-marco-MiniLM-L-6-v2")

def embed(text: str) -> List[float]:
    r = requests.post(EMBED_URL, json={"text": text}, timeout=60)
    r.raise_for_status()
    return r.json()["embedding"]

def qdrant_search(vec: List[float], top_k: int) -> List[Dict[str, Any]]:
    payload = {
        "vector": vec,
        "limit": top_k,
        "with_payload": True,
        "with_vectors": False
    }
    r = requests.post(f"{QDRANT_URL}/collections/{QDRANT_COLLECTION}/points/search", json=payload, timeout=60)
    r.raise_for_status()
    return r.json()["result"]

# Reranker neural (cross-encoder)
def rerank(query: str, candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    try:
        from sentence_transformers import CrossEncoder
        ce = CrossEncoder(CE_MODEL_NAME, max_length=512)
        pairs = [(query, c["payload"].get("text","")) for c in candidates]
        scores = ce.predict(pairs).tolist()
        for c, s in zip(candidates, scores):
            c["rerank_score"] = float(s)
        return sorted(candidates, key=lambda x: x.get("rerank_score", 0.0), reverse=True)
    except Exception as e:
        # fallback: dacă modelul lipsește, păstrează ordinea inițială
        for c in candidates:
            c["rerank_score"] = float(c.get("score", 0.0))
        return candidates

def build_citations(items: List[Dict[str, Any]], max_len: int = 480) -> List[Dict[str, Any]]:
    out = []
    for it in items:
        p = it.get("payload", {})
        txt = (p.get("text") or "")[:max_len]
        uri = p.get("uri") or p.get("source")
        out.append({
            "id": p.get("id") or p.get("doc_id") or p.get("chunk_id") or "chunk",
            "score": it.get("rerank_score", it.get("score")),
            "source": p.get("source"),
            "uri": uri,
            "text": txt
        })
    return out

def generate_answer(query: str, citations: List[Dict[str, Any]]) -> str:
    # dacă ai un endpoint propriu de generare, folosește-l
    if GEN_URL:
        ctx = "\n\n".join([f"[{i+1}] {c['text']}" for i, c in enumerate(citations)])
        prompt = (
            "Răspunde concis și citează fragmente exacte. "
            "Folosește numerotarea [1], [2]… care corespunde contextelor, și nu inventa. "
            f"\n\nÎntrebare: {query}\n\nContext:\n{ctx}\n\nRăspuns:"
        )
        r = requests.post(GEN_URL, json={"prompt": prompt, "max_tokens": 400}, timeout=120)
        if r.ok:
            return r.json().get("text","")
    # fallback (doar concatenează citările)
    joined = "\n\n".join([f"[{i+1}] {c['text']}" for i, c in enumerate(citations[:3])])
    return f"(fără LLM) Posibil răspuns bazat pe pasajele de mai jos:\n\n{joined}"

def handle_query(query: str, top_k: int, use_reranker: bool) -> Dict[str, Any]:
    v = embed(query)
    initial = qdrant_search(v, max(top_k, 6))
    ranked = rerank(query, initial) if use_reranker else initial
    top = ranked[:top_k]
    citations = build_citations(top)
    answer = generate_answer(query, citations)
    return {"answer": answer, "citations": citations, "debug": {"count_initial": len(initial), "count_final": len(top)}}

def main():
    print("RAG worker (with reranker) started.")
    while True:
        job = rq.brpop("jobs:rag", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body); job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            q = j["payload"]["query"]
            top_k = int(j["payload"].get("top_k", 6))
            use_reranker = bool(j["payload"].get("reranker", True))
            log(job_id, f"rag: query='{q[:64]}...' top_k={top_k} reranker={use_reranker}")
            res = handle_query(q, top_k, use_reranker)
            log(job_id, f"rag: done (initial={res['debug']['count_initial']} final={res['debug']['count_final']})")
            mark_done(job_id, res)
        except Exception as e:
            mark_error(job_id, str(e))
            print("[RAG ERR]", e)

if __name__ == "__main__":
    main()
