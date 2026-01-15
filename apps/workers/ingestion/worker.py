import os, time, json, io, requests
import redis
import os, time, json, io, requests
import redis
from bs4 import BeautifulSoup
from pypdf import PdfReader
from urllib.parse import urlparse
from shared.minio_utils import put_bytes
from shared.job_status import mark_running, mark_done, mark_error
from shared.config import REDIS_URL, MINIO_BUCKET_RAW as BUCKET_RAW, MINIO_BUCKET_PROCESSED as BUCKET_PROCESSED

rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)


def fetch_url(url: str) -> bytes:
    headers = {
        "User-Agent": os.getenv(
            "INGEST_USER_AGENT",
            "Mozilla/5.0 (compatible; LFR-Ingestion/1.0; +https://example.com)"
        )
    }
    r = requests.get(url, timeout=30, headers=headers)
    r.raise_for_status()
    return r.content

def extract_text_pdf(blob: bytes) -> str:
    reader = PdfReader(io.BytesIO(blob))
    text = []
    for p in reader.pages:
        text.append(p.extract_text() or "")
    return "\n".join(text)

def extract_text_html(blob: bytes) -> str:
    soup = BeautifulSoup(blob, "html.parser")
    return soup.get_text(" ", strip=True)

def process_payload(payload: dict):
    url = payload["url"]
    raw = fetch_url(url)
    path = urlparse(url).path.lower()

    put_bytes(BUCKET_RAW, f"docs/{os.path.basename(path) or 'index'}", raw)

    if path.endswith(".pdf"):
        text = extract_text_pdf(raw)
    else:
        text = extract_text_html(raw.decode("utf-8", errors="ignore").encode())

    put_bytes(BUCKET_PROCESSED, f"text/{os.path.basename(path) or 'index'}.txt", text.encode("utf-8"))
    return {"stored_raw": True, "stored_text": True}

def main():
    print("Ingestion worker started.")
    while True:
        job = rq.brpop("jobs:ingestion", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body)
        job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            result = process_payload(j["payload"])
            mark_done(job_id, result)
            print(f"[OK] {job_id}")
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[ERR] {job_id}: {e}")

if __name__ == "__main__":
    main()
