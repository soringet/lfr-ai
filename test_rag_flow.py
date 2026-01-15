
import os
import json
import uuid
import time
import redis
from dotenv import load_dotenv

load_dotenv()

# Force localhost for testing
REDIS_URL = "redis://localhost:6379"
r = redis.Redis.from_url(REDIS_URL, decode_responses=True)

def test_rag_flow():
    job_id = uuid.uuid4().hex
    payload = {"query": "What are the dimensions of ALFRED reactor?", "top_k": 3}
    
    print(f"1. Enqueueing job {job_id} to 'jobs:rag'...")
    
    # Push job
    r.lpush("jobs:rag", json.dumps({"job_id": job_id, "payload": payload}))
    
    # Init status
    r.set(f"jobs:status:{job_id}", json.dumps({"status": "enqueued", "job_id": job_id}))
    
    print("2. Job enqueued. Waiting for result...")
    
    start = time.time()
    while time.time() - start < 30:
        raw = r.get(f"jobs:status:{job_id}")
        if raw:
            data = json.loads(raw)
            status = data.get("status")
            print(f"   Status: {status}")
            
            if status == "done":
                print("\nSUCCESS! Job done.")
                print("Result:", json.dumps(data.get("result"), indent=2)[:500] + "...")
                return
            if status == "error":
                print("\nFAILURE! Job error:", data.get("error"))
                return
        else:
            print("   Status: None (key not found)")
            
        time.sleep(1)
        
    print("\nTIMEOUT! Worker did not process job in 30s.")

if __name__ == "__main__":
    test_rag_flow()
