import os
import re
import json
import redis
import time
import uuid

# Configuration
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
PROBLEMS_FILE = r"C:\Users\sorin\.gemini\antigravity\brain\56e448d4-9be8-4bb3-b590-44a94f47173b\lfr_problems.md"

def get_redis_connection():
    return redis.Redis.from_url(REDIS_URL, decode_responses=True)

def parse_problems(file_path):
    topics = []
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            for line in f:
                # Extract bolded terms from bullet points as main topics
                # Format: *   **Topic Name:** Description
                match = re.search(r"\*\s+\*\*(.+?):\*\*", line)
                if match:
                    topic = match.group(1).strip()
                    topics.append(topic)
    except Exception as e:
        print(f"Error parsing file: {e}")
    return topics

def push_job(rq, queue, payload):
    job_id = uuid.uuid4().hex
    job_data = {
        "job_id": job_id,
        "payload": payload,
        "created_at": time.time()
    }
    rq.lpush(f"jobs:{queue}", json.dumps(job_data))
    print(f"[{queue.upper()}] Pushed job {job_id} for query: '{payload.get('query')}'")
    return job_id

def main():
    print("--- LFR Knowledge Population Tool ---")
    
    # 1. Parse Topics
    print(f"Reading topics from: {PROBLEMS_FILE}")
    topics = parse_problems(PROBLEMS_FILE)
    
    if not topics:
        print("No topics found! Check the markdown file format.")
        return

    print(f"Found {len(topics)} topics: {', '.join(topics[:3])}...")

    # 2. Connect to Redis
    try:
        rq = get_redis_connection()
        rq.ping()
        print("Connected to Redis.")
    except Exception as e:
        print(f"Failed to connect to Redis: {e}")
        return

    # 3. Submit Jobs
    print("\nSubmitting search jobs...")
    for topic in topics:
        # Construct a specific query context
        query = f"Lead-cooled Fast Reactor {topic}"
        
        # Job for Arxiv
        push_job(rq, "webfetch", {
            "query": query,
            "source": "arxiv",
            "num_results": 3,
            "ingest": True
        })
        
        # Job for OSTI
        push_job(rq, "webfetch", {
            "query": query,
            "source": "osti",
            "num_results": 2,
            "ingest": True
        })
        
        # Sleep slightly to avoid spamming
        time.sleep(0.1)

    print("\nDone! All jobs pushed to 'webfetch' queue.")
    print("Monitor progress with: docker compose logs -f worker-webfetch")

if __name__ == "__main__":
    main()
