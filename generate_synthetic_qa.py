import argparse
import requests
import json
import csv
import os
import random
import time
from typing import List, Dict

# Configuration
API_URL = os.getenv("API_URL", "http://localhost:8080")
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
COLLECTION = "lfr_docs_v1"
OUTPUT_FILE = "data/synthetic_qa.csv"

def get_random_documents(count: int = 5) -> List[Dict]:
    """Retrieve random documents from Qdrant to use as context"""
    try:
        # We can't easily get "random" from Qdrant directly without id knowledge,
        # so we'll scroll/sample. ideally we'd have a better method.
        # For now, let's try to search with a generic term or fetch points.
        
        # Method: Scroll 100 points and pick random
        response = requests.post(
            f"{QDRANT_URL}/collections/{COLLECTION}/points/scroll",
            json={"limit": 100, "with_payload": True}
        )
        if response.status_code != 200:
            print(f"Error fetching docs: {response.text}")
            return []
            
        points = response.json().get("result", {}).get("points", [])
        if not points:
            print("No documents found in collection.")
            return []
            
        return random.sample(points, min(len(points), count))
        
    except Exception as e:
        print(f"Error: {e}")
        return []

def generate_qa_pair(context_text: str) -> Dict:
    """Use the LLM API to generate a Q&A pair from text"""
    prompt = f"""
    Context information is below:
    ---------------------
    {context_text[:2000]}
    ---------------------
    Given the context information and not prior knowledge, generate a technical question and a correct answer based on the context.
    
    Format the output exactly as JSON:
    {{
        "question": "The generated question?",
        "answer": "The answer based on the context."
    }}
    """
    
    try:
        # Calling the serve/generate endpoint
        # Note: This assumes the serve endpoint is hosting a chat/instruct model appropriate for this.
        # If not, we might need a different prompt style.
        response = requests.post(
            f"{API_URL}/serve/generate",
            json={
                "prompt": prompt,
                "max_new_tokens": 512,
                "temperature": 0.7
            },
            timeout=120
        )
        
        if response.status_code == 200:
            result_text = response.json().get("text", "")
            # Clean up potential markdown
            result_text = result_text.replace("```json", "").replace("```", "").strip()
            # Try to parse JSON
            try:
                qa = json.loads(result_text)
                return qa
            except json.JSONDecodeError:
                # Fallback extraction if JSON fails
                print(f"[WARN] Failed to parse JSON, raw: {result_text[:50]}...")
                return None
        else:
            print(f"LLM API Error: {response.status_code}")
            return None
            
    except Exception as e:
        print(f"Generation Error: {e}")
        return None

def main():
    parser = argparse.ArgumentParser(description="Generate Synthetic Q&A Data")
    parser.add_argument("--count", type=int, default=10, help="Number of pairs to generate")
    args = parser.parse_args()
    
    print(f"Generating {args.count} synthetic Q&A pairs using Context from {COLLECTION}...")
    
    os.makedirs("data", exist_ok=True)
    
    docs = get_random_documents(count=args.count * 2) # Fetch extra to have variety
    if not docs:
        return
        
    pairs = []
    processed_count = 0
    
    for doc in docs:
        if processed_count >= args.count:
            break
            
        payload = doc.get("payload", {})
        text = payload.get("text", "")
        source = payload.get("source", "unknown")
        
        if len(text) < 100: # Skip very short texts
            continue
            
        print(f"Processing doc {doc['id']} from {source}...")
        qa = generate_qa_pair(text)
        
        if qa and "question" in qa and "answer" in qa:
            qa["source_doc_id"] = doc["id"]
            qa["source"] = source
            pairs.append(qa)
            processed_count += 1
            print(f"  [OK] Generated pair {processed_count}/{args.count}")
        else:
            print("  [SKIP] Failed to generate valid pair")
            
        time.sleep(1) # Be nice to the API
        
    # Save to CSV
    if pairs:
        keys = pairs[0].keys()
        with open(OUTPUT_FILE, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(pairs)
        print(f"\nSaved {len(pairs)} pairs to {OUTPUT_FILE}")
    else:
        print("\nNo pairs generated.")

if __name__ == "__main__":
    main()
