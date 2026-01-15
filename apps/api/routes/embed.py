from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import List, Optional
import os
import torch

router = APIRouter()

# Configuration
EMBED_MODEL = os.getenv("EMBED_MODEL", "intfloat/e5-base-v2")
BATCH_SIZE = int(os.getenv("EMBED_BATCH_SIZE", "32"))
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

# Global model instance (lazy loaded)
_model = None
_model_dim = None


def get_model():
    """Lazy load the sentence-transformers model"""
    global _model, _model_dim
    if _model is None:
        try:
            from sentence_transformers import SentenceTransformer
            _model = SentenceTransformer(EMBED_MODEL, device=DEVICE)
            _model_dim = _model.get_sentence_embedding_dimension()
            print(f"✅ Loaded embedding model: {EMBED_MODEL} (dim={_model_dim}, device={DEVICE})")
        except ImportError:
            raise RuntimeError(
                "sentence-transformers not installed. "
                "Run: pip install sentence-transformers"
            )
        except Exception as e:
            raise RuntimeError(f"Failed to load embedding model {EMBED_MODEL}: {str(e)}")
    return _model, _model_dim


class EmbedReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=50000, description="Text to embed")
    normalize: bool = Field(default=True, description="Whether to L2-normalize the embedding")


class BatchEmbedReq(BaseModel):
    texts: List[str] = Field(..., min_items=1, max_items=100, description="List of texts to embed")
    normalize: bool = Field(default=True, description="Whether to L2-normalize embeddings")


@router.post("/embed")
def embed(req: EmbedReq):
    """
    Generate embedding for a single text using sentence-transformers.
    
    For E5 models, prefix query text with "query: " for better retrieval performance.
    Example: "query: What is the neutron cross-section of U-235?"
    """
    try:
        model, dim = get_model()
        
        # E5 models benefit from instruction prefixes
        text = req.text
        if EMBED_MODEL.startswith("intfloat/e5") and not text.startswith("query:"):
            # Auto-prefix for queries (user can override by adding it themselves)
            text = f"query: {text}"
        
        embedding = model.encode(
            text,
            normalize_embeddings=req.normalize,
            convert_to_numpy=True
        )
        
        return {
            "embedding": embedding.tolist(),
            "dim": dim,
            "model": EMBED_MODEL,
            "device": DEVICE
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Embedding failed: {str(e)}")


@router.post("/embed/batch")
def embed_batch(req: BatchEmbedReq):
    """
    Generate embeddings for multiple texts in a single batch (more efficient).
    
    Useful for embedding documents before indexing.
    For E5 models, prefix documents with "passage: " for better retrieval.
    """
    try:
        model, dim = get_model()
        
        # E5 models benefit from passage prefixes for documents
        texts = req.texts
        if EMBED_MODEL.startswith("intfloat/e5"):
            # Auto-prefix passages (assumes batch is for documents, not queries)
            texts = [f"passage: {t}" if not t.startswith("passage:") else t for t in texts]
        
        embeddings = model.encode(
            texts,
            batch_size=BATCH_SIZE,
            normalize_embeddings=req.normalize,
            convert_to_numpy=True,
            show_progress_bar=False
        )
        
        return {
            "embeddings": [emb.tolist() for emb in embeddings],
            "count": len(embeddings),
            "dim": dim,
            "model": EMBED_MODEL,
            "device": DEVICE
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Batch embedding failed: {str(e)}")


@router.get("/embed/info")
def embed_info():
    """Get information about the current embedding model"""
    try:
        model, dim = get_model()
        return {
            "model": EMBED_MODEL,
            "dimension": dim,
            "device": DEVICE,
            "max_seq_length": model.max_seq_length,
            "loaded": True
        }
    except Exception as e:
        return {
            "model": EMBED_MODEL,
            "loaded": False,
            "error": str(e)
        }
