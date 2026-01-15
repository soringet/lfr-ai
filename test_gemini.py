
import os
import google.generativeai as genai
from dotenv import load_dotenv

load_dotenv()
key = os.getenv("GEMINI_API_KEY")
print(f"Key loaded: {bool(key)}")
if key:
    print(f"Key start: {key[:5]}...")
    print(f"Key end: ...{key[-5:]}")
    print(f"Key length: {len(key)}")
    
    try:
        genai.configure(api_key=key.strip())
        print("Listing available models...")
        for m in genai.list_models():
            if 'generateContent' in m.supported_generation_methods:
                print(f"Found: {m.name}")
    except Exception as e:
        print(f"Error: {e}")
else:
    print("No key found!")
