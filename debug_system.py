
import os
import requests
import redis

def check():
    print("-" * 50)
    print("DEBUG SYSTEM STATUS")
    print("-" * 50)

    # 1. Check Qdrant
    try:
        r = requests.get("http://localhost:6333/collections/lfr_docs_v1")
        if r.status_code == 200:
            info = r.json()
            cnt = info.get("result", {}).get("points_count", "Unknown")
            print(f"[Qdrant] Points count: {cnt}")
        else:
            print(f"[Qdrant] Error: {r.status_code} {r.text}")
    except Exception as e:
        print(f"[Qdrant] Connection failed: {e}")

    # 2. Check Redis Queues
    try:
        r = redis.from_url("redis://localhost:6379", decode_responses=True)
        print(f"[Redis] jobs:webfetch length: {r.llen('jobs:webfetch')}")
        print(f"[Redis] jobs:rag length: {r.llen('jobs:rag')}")
    except Exception as e:
        print(f"[Redis] Connection failed: {e}")

if __name__ == "__main__":
    check()
