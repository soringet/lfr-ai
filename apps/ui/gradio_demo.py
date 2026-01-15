"""
LFR-AI Gradio Demo Interface

Professional demo interface for stakeholders to interact with:
- RAG Q&A system for nuclear data queries
- Model generation with fine-tuned LoRA adapters
- Semantic embedding similarity testing

Usage:
    python apps/ui/gradio_demo.py
    
Then open: http://localhost:7860
"""

import os
import gradio as gr
import requests
import numpy as np
from typing import List, Dict, Optional

# Configuration
API_URL = os.getenv("API_URL", "http://localhost:8080")
GRADIO_PORT = int(os.getenv("GRADIO_SERVER_PORT", "7860"))
GRADIO_HOST = os.getenv("GRADIO_SERVER_NAME", "0.0.0.0")

# ============================================================================
# API Helper Functions
# ============================================================================

def check_api_health(retries: int = 5, delay: int = 2) -> bool:
    """Check if the LFR-AI API is reachable with retries"""
    import time
    for i in range(retries):
        try:
            response = requests.get(f"{API_URL}/health", timeout=5)
            if response.status_code == 200:
                return True
        except Exception:
            pass
        if i < retries - 1:
            time.sleep(delay)
    return False


def rag_query(question: str, top_k: int, use_reranker: bool) -> tuple[str, str]:
    """
    Query the RAG system
    Returns: (answer, sources_html)
    """
    if not question.strip():
        return "Please enter a question.", ""
    
    try:
        response = requests.post(
            f"{API_URL}/rag/query",
            json={
                "query": question,
                "top_k": top_k,
                "reranker": use_reranker
            },
            timeout=600
        )
        
        if response.status_code == 200:
            data = response.json()
            
            # Extract answer (this depends on your RAG response structure)
            if "enqueued" in data and data["enqueued"]:
                # Async job - return job ID
                job_id = data.get("job_id", "unknown")
                return f"Query enqueued. Job ID: {job_id}\n\nCheck status at: {API_URL}/jobs/{job_id}/status", ""
            
            # If synchronous result available
            if isinstance(data, dict):
                if "answer" in data:
                    # RAG generation mode
                    answer = data["answer"]
                    sources = data.get("hits", data.get("sources", data.get("context", [])))
                elif "hits" in data:
                    # RAG retrieval only mode (worker returns named hits)
                    answer = f"Found {len(data['hits'])} relevant documents."
                    sources = data["hits"]
                else: 
                     answer = data.get("result", "No answer found")
                     sources = data.get("sources", data.get("context", []))
            else:
                 answer = str(data)
                 sources = []
            
            # Format sources if available
            sources_html = ""
            # Format sources if available
            sources_html = ""
            if sources:
                sources_html = "<h4>Retrieved Sources:</h4>"
                for i, src in enumerate(sources[:top_k], 1):
                    if isinstance(src, dict):
                        # Try to find text/quote content
                        content = src.get("quote", src.get("text", src.get("payload", {}).get("text", str(src))))
                        
                        # Try to find score
                        score = src.get("rerank_score", src.get("score", src.get("payload", {}).get("score", "N/A")))
                        if isinstance(score, float):
                            score = f"{score:.4f}"
                            
                        # Try to find source name / title
                        title = src.get("title") or src.get("source", "Unknown Source")
                        url = src.get("url") or src.get("pdf_url")
                        
                        source_display = f"<a href='{url}' target='_blank' style='color: #4da6ff; text-decoration: none;'>{title}</a>" if url else title

                        sources_html += f"<div style='margin: 10px 0; padding: 10px; background: #2d2d2d; color: #ffffff; border-radius: 5px;'>"
                        sources_html += f"<b>Source {i}:</b> {source_display} <span style='float:right; opacity:0.8; font-size:0.9em'>(Score: {score})</span><br>"
                        sources_html += f"<div style='margin-top: 5px; font-style: italic; opacity: 0.9;'>\"{content[:400]}...\"</div></div>"
                    else:
                        sources_html += f"<div style='margin: 10px 0; background: #f0f0f0; padding: 5px;'><b>Source {i}:</b> {str(src)[:200]}...</div>"
            
            return str(answer), sources_html
        else:
            return f"Error {response.status_code}: {response.text}", ""
            
    except requests.exceptions.ConnectionError:
        return "Cannot connect to LFR-AI API. Make sure the API server is running on port 8080.", ""
    except requests.exceptions.Timeout:
        return "Request timed out. The query might be taking longer than expected.", ""
    except Exception as e:
        return f"Error: {str(e)}", ""


def get_available_adapters() -> List[str]:
    """Get list of available LoRA adapters"""
    try:
        response = requests.get(f"{API_URL}/serve/adapters", timeout=10)
        if response.status_code == 200:
            data = response.json()
            items = data.get("items", [])
            if items:
                return [item.get("object", "unknown") for item in items]
        return ["No adapters available"]
    except:
        return ["Error loading adapters"]


def generate_text(prompt: str, adapter: str, max_tokens: int, temperature: float, top_p: float) -> str:
    """Generate text using the model serving API"""
    if not prompt.strip():
        return "Please enter a prompt."
    
    try:
        # First, load the selected adapter if not default
        if adapter and adapter != "No adapters available":
            try:
                load_response = requests.post(
                    f"{API_URL}/serve/adapter/load",
                    json={"object": adapter},
                    timeout=60
                )
                if load_response.status_code != 200:
                    return f"Failed to load adapter: {load_response.text}"
            except Exception as e:
                return f"Error loading adapter: {str(e)}"
        
        # Generate text
        gen_response = requests.post(
            f"{API_URL}/serve/generate",
            json={
                "prompt": prompt,
                "max_new_tokens": max_tokens,
                "temperature": temperature,
                "top_p": top_p
            },
            timeout=600
        )
        
        if gen_response.status_code == 200:
            data = gen_response.json()
            generated = data.get("text", "No generation returned")
            adapter_info = data.get("adapter", "unknown")
            return f"[Using adapter: {adapter_info}]\n\n{generated}"
        else:
            return f"Error {gen_response.status_code}: {gen_response.text}"
            
    except requests.exceptions.ConnectionError:
        return "Cannot connect to model serving API. Make sure the serving server is running."
    except requests.exceptions.Timeout:
        return "Request timed out. Model might be loading for the first time (can take 1-2 minutes)."
    except Exception as e:
        return f"Error: {str(e)}"


def calculate_similarity(text1: str, text2: str) -> tuple[str, str]:
    """Calculate semantic similarity between two texts"""
    if not text1.strip() or not text2.strip():
        return "Please enter both texts.", ""
    
    try:
        # Get embeddings
        emb1_resp = requests.post(
            f"{API_URL}/embed",
            json={"text": text1},
            timeout=30
        )
        emb2_resp = requests.post(
            f"{API_URL}/embed",
            json={"text": text2},
            timeout=30
        )
        
        if emb1_resp.status_code == 200 and emb2_resp.status_code == 200:
            emb1 = np.array(emb1_resp.json()["embedding"])
            emb2 = np.array(emb2_resp.json()["embedding"])
            
            # Cosine similarity (embeddings are already normalized)
            similarity = float(np.dot(emb1, emb2))
            
            # Create interpretation
            if similarity > 0.9:
                interpretation = "Very High Similarity - Texts are semantically nearly identical"
                color = "#00ff00"
            elif similarity > 0.8:
                interpretation = "High Similarity - Texts are closely related"
                color = "#7fff00"
            elif similarity > 0.7:
                interpretation = "Moderate Similarity - Texts share common themes"
                color = "#ffff00"
            elif similarity > 0.6:
                interpretation = "Low Similarity - Texts are somewhat related"
                color = "#ff7f00"
            else:
                interpretation = "Very Low Similarity - Texts are mostly unrelated"
                color = "#ff0000"
            
            result = f"Cosine Similarity: {similarity:.4f}"
            
            # Create visualization
            viz_html = f"""
            <div style='text-align: center; padding: 20px;'>
                <div style='font-size: 48px; font-weight: bold; color: {color};'>
                    {similarity:.3f}
                </div>
                <div style='font-size: 18px; margin-top: 10px;'>
                    {interpretation}
                </div>
                <div style='width: 100%; height: 30px; background: linear-gradient(to right, #ff0000, #ffff00, #00ff00); 
                            margin-top: 20px; border-radius: 15px; position: relative;'>
                    <div style='position: absolute; left: {similarity * 100}%; top: -5px; 
                                width: 4px; height: 40px; background: white; border: 2px solid black;'></div>
                </div>
                <div style='display: flex; justify-content: space-between; margin-top: 5px; font-size: 12px;'>
                    <span>0.0 (Unrelated)</span>
                    <span>1.0 (Identical)</span>
                </div>
            </div>
            """
            
            return result, viz_html
        else:
            return f"Error getting embeddings", ""
            
    except requests.exceptions.ConnectionError:
        return "Cannot connect to API. Make sure the server is running on port 8080.", ""
    except Exception as e:
        return f"Error: {str(e)}", ""


# ============================================================================
# Gradio Interface
# ============================================================================

def create_interface():
    """Create the Gradio interface"""
    
    demo = gr.Blocks()
    
    with demo:
        
        gr.Markdown(
            """
            # 🔬 LFR-AI: Nuclear Data Analysis Platform
            ### Interactive Demo for Lead-Cooled Fast Reactor AI System
            
            Explore RAG-powered Q&A, fine-tuned model generation, and semantic embeddings.
            """
        )
        
        # Check API health on load
        api_status = "🟢 API Connected" if check_api_health() else "🔴 API Disconnected"
        gr.Markdown(f"**Status:** {api_status} | **API URL:** `{API_URL}`")
        
        with gr.Tabs(elem_id="main_tabs"):
            
            # ================================================================
            # TAB 1: RAG Q&A
            # ================================================================
            with gr.Tab("RAG Q&A"):
                gr.Markdown(
                    """
                    ### Ask Questions About Nuclear Data
                    Query the knowledge base of nuclear reactor documentation, research papers, and technical data.
                    """
                )
                
                with gr.Row():
                    with gr.Column(scale=2):
                        rag_question = gr.Textbox(
                            label="Your Question",
                            placeholder="e.g., What is the neutron cross-section of U-235 at thermal energies?",
                            lines=3
                        )
                        
                        with gr.Row():
                            rag_top_k = gr.Slider(
                                minimum=1,
                                maximum=20,
                                value=8,
                                step=1,
                                label="Number of Sources (top_k)",
                                info="How many relevant documents to retrieve"
                            )
                            rag_reranker = gr.Checkbox(
                                label="Use Reranker",
                                value=True,
                                info="Improve result quality with reranking"
                            )
                        
                        rag_submit = gr.Button("🔍 Query", variant="primary", size="lg")
                    
                    with gr.Column(scale=3):
                        rag_answer = gr.Textbox(
                            label="Answer",
                            lines=10,
                            show_copy_button=True
                        )
                        rag_sources = gr.HTML(label="Retrieved Sources")
                
                # Examples
                gr.Examples(
                    examples=[
                        ["What are the main advantages of lead-cooled fast reactors?", 8, True],
                        ["Explain neutron flux distribution in reactor cores", 5, True],
                        ["What is the melting point of lead coolant?", 3, False],
                    ],
                    inputs=[rag_question, rag_top_k, rag_reranker],
                )
                
                rag_submit.click(
                    fn=rag_query,
                    inputs=[rag_question, rag_top_k, rag_reranker],
                    outputs=[rag_answer, rag_sources],
                    api_name="rag_query"
                )
            
            # ================================================================
            # TAB 2: Model Generation
            # ================================================================
            with gr.Tab("Model Generation"):
                gr.Markdown(
                    """
                    ### Generate Text with Fine-Tuned Models
                    Use LoRA-adapted models trained on nuclear physics and reactor data.
                    """
                )
                
                with gr.Row():
                    with gr.Column(scale=2):
                        model_adapter = gr.Dropdown(
                            choices=get_available_adapters(),
                            label="LoRA Adapter",
                            value=None,
                            info="Select a fine-tuned model adapter"
                        )
                        
                        model_prompt = gr.Textbox(
                            label="Prompt",
                            placeholder="e.g., Explain the principles of fast neutron reactors...",
                            lines=5
                        )
                        
                        with gr.Accordion("Generation Parameters", open=False):
                            model_max_tokens = gr.Slider(
                                minimum=50,
                                maximum=1000,
                                value=256,
                                step=50,
                                label="Max Tokens"
                            )
                            model_temperature = gr.Slider(
                                minimum=0.1,
                                maximum=2.0,
                                value=0.7,
                                step=0.1,
                                label="Temperature",
                                info="Higher = more creative, Lower = more focused"
                            )
                            model_top_p = gr.Slider(
                                minimum=0.1,
                                maximum=1.0,
                                value=0.9,
                                step=0.05,
                                label="Top-p (Nucleus Sampling)"
                            )
                        
                        model_submit = gr.Button("✨ Generate", variant="primary", size="lg")
                    
                    with gr.Column(scale=3):
                        model_output = gr.Textbox(
                            label="Generated Text",
                            lines=15,
                            show_copy_button=True
                        )
                
                model_submit.click(
                    fn=generate_text,
                    inputs=[model_prompt, model_adapter, model_max_tokens, model_temperature, model_top_p],
                    outputs=model_output,
                    api_name="generate_text"
                )
            
            # ================================================================
            # TAB 3: Embedding Similarity
            # ================================================================
            with gr.Tab("Embedding Similarity"):
                gr.Markdown(
                    """
                    ### Test Semantic Similarity
                    Compare how semantically similar two texts are using E5-base-v2 embeddings.
                    """
                )
                
                with gr.Row():
                    with gr.Column():
                        emb_text1 = gr.Textbox(
                            label="Text A",
                            placeholder="Enter first text...",
                            lines=4
                        )
                        emb_text2 = gr.Textbox(
                            label="Text B",
                            placeholder="Enter second text...",
                            lines=4
                        )
                        
                        emb_submit = gr.Button("🧮 Calculate Similarity", variant="primary", size="lg")
                    
                    with gr.Column():
                        emb_result = gr.Textbox(label="Similarity Score", lines=2)
                        emb_viz = gr.HTML(label="Visualization")
                
                # Examples
                gr.Examples(
                    examples=[
                        ["Lead coolant temperature in reactor core", "Temperature of lead in nuclear reactor"],
                        ["Neutron cross-section data", "Quantum mechanics principles"],
                        ["Fast reactor design", "Light water reactor design"],
                    ],
                    inputs=[emb_text1, emb_text2],
                )
                
                emb_submit.click(
                    fn=calculate_similarity,
                    inputs=[emb_text1, emb_text2],
                    outputs=[emb_result, emb_viz],
                    api_name="calculate_similarity"
                )
        
        gr.Markdown(
            """
            ---
            **LFR-AI v0.2** | Powered by sentence-transformers, FastAPI, Qdrant | 
            [API Docs](http://localhost:8080/docs)
            """
        )
    
    return demo


# ============================================================================
# Launch
# ============================================================================

if __name__ == "__main__":
    print("=" * 70)
    print("LFR-AI Gradio Demo")
    print("=" * 70)
    
    # Check API health
    if check_api_health():
        print(f"API is reachable at {API_URL}")
    else:
        print(f"WARNING: Cannot connect to API at {API_URL}")
        print("   Make sure the API server is running:")
        print(f"   python -m uvicorn apps.api.app:app --port 8080")
        print()
    
    print(f"Starting Gradio interface on http://{GRADIO_HOST}:{GRADIO_PORT}")
    print("=" * 70)
    
    demo = create_interface()
    demo.launch(
        server_name=GRADIO_HOST,
        server_port=GRADIO_PORT,
        share=False,  # Set to True for public Gradio link
        show_error=True
    )
