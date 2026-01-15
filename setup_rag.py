"""
Setup complet RAG: Creare colecție + Indexare documente sample

Usage:
    python setup_rag.py
"""
import requests
import time

QDRANT_URL = "http://localhost:6333"
API_URL = "http://localhost:8080"
COLLECTION = "lfr_docs_v1"

def create_collection():
    print("1. Creating Qdrant collection...")
    try:
        response = requests.put(
            f"{QDRANT_URL}/collections/{COLLECTION}",
            json={"vectors": {"size": 768, "distance": "Cosine"}}
        )
        if response.status_code in [200, 409]:  # 409 = already exists
            print("   [OK] Collection ready")
        else:
            print(f"   [ERR] Failed: {response.text}")
            return False
    except Exception as e:
        print(f"   [ERR] Error: {e}")
        print("   Make sure Qdrant is running on http://localhost:6333")
        return False
    return True

def index_samples():
    print("\n2. Indexing sample documents...")
    
    samples = [
        "Lead-cooled fast reactors use molten lead coolant. Melting point: 327°C.",
        "U-235 thermal neutron cross-section: ~680 barns for fission.",
        "Fast reactors use fast neutrons (>0.1 MeV) without moderator.",
        "Lead coolant advantages: inert, high boiling point (1750°C), good heat transfer.",
        "Neutron flux distribution in reactor cores varies with position and energy.",
        "Safety systems in nuclear reactors include control rods and emergency cooling.",
        "Breeding ratio in fast reactors can exceed 1.0, producing more fuel than consumed.",
        "Coolant temperature affects reactor efficiency and safety margins.",
    ]
    
    for i, text in enumerate(samples):
        print(f"   Processing {i+1}/{len(samples)}...", end="")
        
        try:
            # Get embedding
            emb_resp = requests.post(f"{API_URL}/embed", json={"text": text}, timeout=30)
            if emb_resp.status_code != 200:
                print(f" [ERR] Embedding failed: {emb_resp.text}")
                continue
            
            embedding = emb_resp.json()["embedding"]
            
            # Upsert to Qdrant
            qdrant_resp = requests.put(
                f"{QDRANT_URL}/collections/{COLLECTION}/points",
                json={
                    "points": [{
                        "id": i + 1,
                        "vector": embedding,
                        "payload": {"text": text, "source": "sample", "id": i+1}
                    }]
                }
            )
            
            if qdrant_resp.status_code == 200:
                print(" [OK]")
            else:
                print(f" [ERR] {qdrant_resp.text}")
        except Exception as e:
            print(f" [ERR] Error: {e}")
    
    return True

def verify():
    print("\n3. Verification...")
    try:
        response = requests.get(f"{QDRANT_URL}/collections/{COLLECTION}")
        if response.status_code == 200:
            data = response.json()
            points = data["result"]["points_count"]
            vectors = data["result"].get("vectors_count", points)
            print(f"   [OK] Collection has {points} documents ({vectors} vectors)")
            return True
        else:
            print(f"   [ERR] Failed: {response.text}")
            return False
    except Exception as e:
        print(f"   [ERR] Error: {e}")
        return False

def test_search():
    print("\n4. Testing search...")
    try:
        # Get embedding for query
        query = "What is the melting point of lead?"
        print(f'   Query: "{query}"')
        
        emb_resp = requests.post(f"{API_URL}/embed", json={"text": query}, timeout=30)
        if emb_resp.status_code != 200:
            print(f"   [ERR] Embedding failed")
            return False
        
        query_vector = emb_resp.json()["embedding"]
        
        # Search in Qdrant - REQUEST PAYLOAD EXPLICITLY
        search_resp = requests.post(
            f"{QDRANT_URL}/collections/{COLLECTION}/points/search",
            json={
                "vector": query_vector, 
                "limit": 3,
                "with_payload": True
            }
        )
        
        if search_resp.status_code == 200:
            results = search_resp.json()["result"]
            print(f"   [OK] Found {len(results)} results:")
            for i, res in enumerate(results, 1):
                score = res.get("score", 0.0)
                # Safely access payload
                payload = res.get("payload", {})
                if payload and "text" in payload:
                    text = payload["text"]
                    print(f"      {i}. Score: {score:.3f} - {text[:60]}...")
                else:
                    print(f"      {i}. Score: {score:.3f} - [No text content] ID: {res.get('id')}")
                    print(f"         Full Res: {res}")
            return True
        else:
            print(f"   [ERR] Search failed: {search_resp.text}")
            return False
    except Exception as e:
        print(f"   [ERR] Error: {e}")
        return False

if __name__ == "__main__":
    print("=" * 70)
    print("LFR-AI RAG Setup")
    print("=" * 70)
    print()
    print("Prerequisites:")
    print("  - Qdrant running on http://localhost:6333")
    print("  - API running on http://localhost:8080")
    print()
    
    if not create_collection():
        print("\n[ERR] Setup failed at step 1")
        exit(1)
    
    time.sleep(1)
    
    if not index_samples():
        print("\n[ERR] Setup failed at step 2")
        exit(1)
    
    time.sleep(1)
    
    if not verify():
        print("\n[ERR] Setup failed at step 3")
        exit(1)
    
    time.sleep(1)
    
    if not test_search():
        print("\n[ERR] Setup failed at step 4")
        exit(1)
    
    print("\n" + "=" * 70)
    print(" [OK] RAG Setup Complete!")
    print("=" * 70)
    print("\nNext steps:")
    print("  1. Open Gradio: http://localhost:7860")
    print("  2. Go to 'RAG Q&A' tab")
    print('  3. Try query: "What is the melting point of lead?"')
    print()
    print("Add more documents:")
    print("  - Use populate_rag_sample.py for manual indexing")
    print("  - Use /ingest/start API for web scraping")
    print("  - Check rag_population_guide.md for details")
