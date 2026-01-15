import io
import json
import os
import re
import time
import uuid
from typing import List, Dict, Any, Optional

import feedparser
import redis
import requests
from pypdf import PdfReader
from sentence_transformers import SentenceTransformer

from shared.minio_utils import put_bytes
from shared.vectorstore import upsert_points
from shared.job_status import mark_running, mark_done, mark_error

from shared.config import REDIS_URL, MINIO_BUCKET_PROCESSED as BUCKET_PROCESSED, EMBED_MODEL as CONF_EMBED_MODEL
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

EMBED_MODEL = os.getenv("EMBED_MODEL", CONF_EMBED_MODEL)
ALLOWED_SOURCES = {"arxiv", "osti", "generic"}
MAX_PDF_BYTES = int(os.getenv("WEBFETCH_MAX_PDF_BYTES", str(25 * 1024 * 1024)))  # 25 MB default
TIMEOUT = float(os.getenv("WEBFETCH_TIMEOUT", "15"))
CHUNK_CHARS = int(os.getenv("WEBFETCH_CHUNK_CHARS", "1400"))

embedder = SentenceTransformer(EMBED_MODEL)


def slugify(text: str) -> str:
    base = re.sub(r"[^\w\s-]", "", text).strip().lower()
    base = re.sub(r"[-\s]+", "-", base)
    return base or uuid.uuid4().hex


def clean_text(txt: str) -> str:
    return re.sub(r"\s+", " ", (txt or "")).strip()


def chunk_text(text: str, max_chars: int = CHUNK_CHARS) -> List[str]:
    chunks = []
    current = []
    length = 0
    words = text.split()
    for w in words:
        wl = len(w) + 1
        if length + wl > max_chars and current:
            chunks.append(" ".join(current))
            current, length = [], 0
        current.append(w)
        length += wl
    if current:
        chunks.append(" ".join(current))
    return chunks


def fetch_pdf(url: str) -> bytes:
    r = requests.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    if r.headers.get("content-length"):
        size = int(r.headers["content-length"])
        if size > MAX_PDF_BYTES:
            raise RuntimeError(f"PDF too large ({size} bytes)")
    data = r.content
    if len(data) > MAX_PDF_BYTES:
        raise RuntimeError(f"PDF too large after download ({len(data)} bytes)")
    ctype = r.headers.get("content-type", "")
    if "pdf" not in ctype and not url.lower().endswith(".pdf"):
        raise RuntimeError(f"Not a PDF (content-type: {ctype})")
    return data


def extract_text_pdf(blob: bytes) -> str:
    reader = PdfReader(io.BytesIO(blob))
    text_parts = []
    for page in reader.pages:
        text_parts.append(page.extract_text() or "")
    return "\n".join(text_parts)


def search_arxiv(query: str, k: int) -> List[Dict[str, Any]]:
    from urllib.parse import quote_plus

    url = f"http://export.arxiv.org/api/query?search_query=all:{quote_plus(query)}&start=0&max_results={k}"
    feed = feedparser.parse(url)
    results = []
    for entry in feed.entries[:k]:
        title = entry.get("title", "").strip()
        summary = entry.get("summary", "").strip()
        pdf_link = None
        for l in entry.get("links", []):
            href = l.get("href")
            if href and "pdf" in l.get("type", ""):
                pdf_link = href
                break
        if not pdf_link and entry.get("id"):
            # build default pdf link from arXiv id
            eid = entry["id"].split("/")[-1]
            pdf_link = f"https://arxiv.org/pdf/{eid}.pdf"
        results.append(
            {
                "source": "arxiv",
                "title": title,
                "summary": summary,
                "pdf_url": pdf_link,
                "url": entry.get("id"),
                "doi": entry.get("arxiv_doi"),
            }
        )
    return results


def search_osti(query: str, k: int) -> List[Dict[str, Any]]:
    # Basic OSTI search; if endpoint/params differ, adjust URL/query.
    from urllib.parse import quote_plus

    url = f"https://www.osti.gov/api/v1/records?search={quote_plus(query)}&size={k}&page=0"
    r = requests.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    data = r.json()
    items = data.get("records", []) if isinstance(data, dict) else []
    results = []
    for it in items[:k]:
        title = it.get("title", "")
        pdf_url = (it.get("osti_id") and f"https://www.osti.gov/servlets/purl/{it['osti_id']}") or None
        results.append(
            {
                "source": "osti",
                "title": title,
                "summary": it.get("description", ""),
                "pdf_url": pdf_url,
                "url": it.get("landing_page"),
                "doi": it.get("doi"),
            }
        )
    return results


from bs4 import BeautifulSoup

def extract_text_html(blob: bytes) -> str:
    try:
        soup = BeautifulSoup(blob, "html.parser")
        # Remove script and style elements
        for script in soup(["script", "style"]):
            script.decompose()
        return soup.get_text(separator=" ", strip=True)
    except Exception as e:
        print(f"[WARN] HTML parsing failed: {e}")
        return ""

def fetch_url_content(url: str, strict_pdf: bool = True) -> (bytes, str):
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) LFR-AI/1.0"}
        r = requests.get(url, timeout=TIMEOUT, headers=headers)
        r.raise_for_status()
        if r.headers.get("content-length"):
            size = int(r.headers["content-length"])
            if size > MAX_PDF_BYTES:
                raise RuntimeError(f"File too large ({size} bytes)")
        
        ctype = r.headers.get("content-type", "").lower()
        if strict_pdf and "pdf" not in ctype and not url.lower().endswith(".pdf"):
            raise RuntimeError(f"Not a PDF (content-type: {ctype})")
            
        return r.content, ctype
    except Exception as e:
        raise RuntimeError(f"Fetch failed for {url}: {e}")

def fetch_and_build_text(item: Dict[str, Any]) -> str:
    title = item.get("title") or ""
    summary = item.get("summary") or ""
    url = item.get("url") or ""
    pdf_url = item.get("pdf_url")

    body = ""
    # Try PDF first
    if pdf_url:
        try:
            blob, _ = fetch_url_content(pdf_url, strict_pdf=True)
            body = extract_text_pdf(blob)
        except Exception as e:
            print(f"[WARN] PDF fetch failed for {pdf_url}: {e}", flush=True)

    # If no PDF body (failed or no PDF link), try Generic URL fetch (HTML)
    if not body and url and item.get("source") == "generic":
        try:
            print(f"[WEBFETCH] Attempting HTML fetch for: {url}")
            blob, ctype = fetch_url_content(url, strict_pdf=False)
            if "pdf" in ctype:
                 body = extract_text_pdf(blob)
            else:
                 body = extract_text_html(blob)
        except Exception as e:
           print(f"[WARN] HTML fetch failed for {url}: {e}", flush=True)

    if not body:
        body = summary
    header = f"TITLE: {title}\nURL: {url}\nSOURCE: {item.get('source')}\nDOI: {item.get('doi')}\n\n"
    return header + body


def store_and_ingest(text: str, item: Dict[str, Any], ingest: bool = True):
    cleaned = clean_text(text)
    if not cleaned:
        return {"skipped": True, "reason": "empty_text"}
    slug = slugify(item.get("title") or item.get("url") or uuid.uuid4().hex)
    object_key = f"web/{item.get('source','unk')}/{slug}.txt"
    put_bytes(BUCKET_PROCESSED, object_key, cleaned.encode("utf-8"))

    if ingest:
        chunks = chunk_text(cleaned)
        if not chunks:
            return {"stored": True, "ingested": False, "reason": "no_chunks"}
        vecs = embedder.encode(chunks).tolist()
        payloads = []
        now = int(time.time())
        for chunk in chunks:
            payloads.append(
                {
                    "source": object_key,
                    "url": item.get("url"),
                    "title": item.get("title"),
                    "source_type": item.get("source"),
                    "fetched_at": now,
                }
            )
        upsert_points(vecs, payloads)
        return {"stored": True, "ingested": True, "chunks": len(chunks), "object_key": object_key}
    return {"stored": True, "ingested": False, "object_key": object_key}


def process_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    query = payload["query"]
    k = int(payload.get("num_results", 5))
    src = payload.get("source", "arxiv")
    ingest = bool(payload.get("ingest", True))

    if src not in ALLOWED_SOURCES:
        raise RuntimeError(f"Source {src} not allowed. Allowed: {', '.join(sorted(ALLOWED_SOURCES))}")

    if src == "arxiv":
        items = search_arxiv(query, k)
    elif src == "osti":
        items = search_osti(query, k)
    elif src == "generic":
        # Treating 'query' as the URL since generic source doesn't search, it just fetches
        # But wait, populate_knowledge.py cmd_ingest passes "url".
        # Let's adjust process_payload to read "url" if source is generic.
        url = payload.get("url")
        if not url:
           raise ValueError("URL required for generic source")
        items = [{
            "source": "generic",
            "title": payload.get("title", "External Resource"),
            "url": url,
            "pdf_url": url if url.lower().endswith(".pdf") else None,
            "summary": "External resource ingested via URL",
            "doi": None
        }]
    else:
        raise RuntimeError(f"Unknown source {src}")

    results = []
    for it in items:
        try:
            text = fetch_and_build_text(it)
            res = store_and_ingest(text, it, ingest=ingest)
            res["title"] = it.get("title")
            res["url"] = it.get("url")
            results.append(res)
            print(f"[WEBFETCH OK] {it.get('title','?')}: {res}", flush=True)
        except Exception as e:
            print(f"[WEBFETCH ERR] {it.get('title','?')}: {e}", flush=True)
            results.append({"title": it.get("title"), "url": it.get("url"), "error": str(e)})
    return {"items": results, "source": src}


def main():
    print("WebFetch worker started (arXiv/OSTI)", flush=True)
    while True:
        job = rq.brpop("jobs:webfetch", timeout=5)
        if not job:
            continue
        _, body = job
        j = json.loads(body)
        job_id = j.get("job_id", "?")
        try:
            mark_running(job_id)
            result = process_payload(j["payload"])
            mark_done(job_id, result)
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[WEBFETCH ERR] {job_id}: {e}", flush=True)


if __name__ == "__main__":
    main()
