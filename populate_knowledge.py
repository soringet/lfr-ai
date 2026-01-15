import argparse
import uuid
import json
import redis
import os
import time
import requests
from typing import List, Dict

# Configuration
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

KNOWN_SOURCES = [
    # International Atomic Energy Agency (IAEA)
    "https://www.iaea.org/topics/fast-reactors",
    "https://www.iaea.org/publications/12235/status-of-fast-reactor-research-and-technology-development",
    
    # Generation IV International Forum
    "https://www.gen-4.org/gif/jcms/c_42149/lead-cooled-fast-reactor-lfr",
    
    # World Nuclear Association
    "https://world-nuclear.org/information-library/nuclear-fuel-cycle/nuclear-power-reactors/nuclear-reactor-designs-per-country.aspx",
]

def push_job(queue: str, payload: Dict):
    job_id = uuid.uuid4().hex
    job_data = {
        "job_id": job_id,
        "payload": payload,
        "created_at": time.time()
    }
    rq.lpush(f"jobs:{queue}", json.dumps(job_data))
    print(f"[{queue.upper()}] Pushed job {job_id}")
    return job_id

def cmd_search(query: str, limit: int = 5):
    """Search arXiv/OSTI via webfetch worker"""
    print(f"Searching arXiv/OSTI for: '{query}'")
    # arXiv
    push_job("webfetch", {
        "query": query,
        "source": "arxiv",
        "num_results": limit,
        "ingest": True
    })
    # OSTI
    push_job("webfetch", {
        "query": query,
        "source": "osti",
        "num_results": limit,
        "ingest": True
    })

def cmd_ingest(url: str):
    """Direct ingestion of a URL via webfetch worker"""
    print(f"Ingesting URL: {url}")
    push_job("webfetch", {
        "query": "direct_url", # Placeholder
        "url": url,
        "source": "generic",
        "ingest": True
    })

def cmd_scholar(query: str, limit: int = 5):
    """
    Search for PDF documents from academic/scientific domains.
    """
    print(f"Searching 'Scholar' (via generic web search) for: '{query}'")
    
    # Construct a query targeting common open access and nuclear repositories
    # Including: iaea.org, nrc.gov, arxiv.org (though handled separately), sciencedirect (open access part), researchgate (sometimes)
    domains = "site:iaea.org OR site:nrc.gov OR site:world-nuclear.org OR site:osti.gov OR site:sciencedirect.com"
    full_query = f"{query} {domains} filetype:pdf"
    
    print(f"...querying: {full_query}")
    cmd_web(full_query, limit)

def cmd_web(query: str, limit: int = 5):
    """Generl web search to find PDFs"""
    print(f"Web Search for: '{query}'")
    
    try:
        from duckduckgo_search import DDGS
        results = DDGS().text(query, max_results=limit)
        
        for r in results:
            url = r.get("href")
            title = r.get("title")
            if url:
                safe_title = title.encode('utf-8', 'replace').decode('utf-8')
                print(f"Found: {safe_title} ({url})")
                cmd_ingest(url)
                
    except ImportError:
        print("[WARN] 'duckduckgo-search' not installed. Running simple placeholder search.")
        print("Tip: pip install duckduckgo-search")

def cmd_auto():
    """Bootstrap from known sources"""
    print("Bootstrapping from KNOWN_SOURCES...")
    for url in KNOWN_SOURCES:
        cmd_ingest(url)
    
    print("Triggering standard LFR searches...")
    cmd_search("lead cooled fast reactor", limit=5)
    cmd_search("LFR safety analysis", limit=3)
    cmd_search("ALFRED reactor design", limit=3)

def main():
    parser = argparse.ArgumentParser(description="Populate LFR Knowledge Base")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Search (arXiv/OSTI)
    p_search = subparsers.add_parser("search")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("--limit", type=int, default=5)

    # Ingest (Direct URL)
    p_ingest = subparsers.add_parser("ingest")
    p_ingest.add_argument("url", help="URL to ingest")

    # Scholar (Google Scholar / PDFs)
    p_scholar = subparsers.add_parser("scholar")
    p_scholar.add_argument("query", help="Search query")
    p_scholar.add_argument("--limit", type=int, default=5)

    # Web (General Search)
    p_web = subparsers.add_parser("web")
    p_web.add_argument("query", help="Search query")
    p_web.add_argument("--limit", type=int, default=5)

    # Auto
    p_auto = subparsers.add_parser("auto")

    args = parser.parse_args()

    if args.command == "search":
        cmd_search(args.query, args.limit)
    elif args.command == "ingest":
        cmd_ingest(args.url)
    elif args.command == "scholar":
        cmd_scholar(args.query, args.limit)
    elif args.command == "web":
        cmd_web(args.query, args.limit)
    elif args.command == "auto":
        cmd_auto()

if __name__ == "__main__":
    main()
