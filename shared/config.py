import os

# Redis
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

# Qdrant
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")

# MinIO
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://localhost:9000")
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "minio")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "minio12345")
MINIO_BUCKET_RAW = os.getenv("MINIO_BUCKET_RAW", "raw")
MINIO_BUCKET_PROCESSED = os.getenv("MINIO_BUCKET_PROCESSED", "processed")
MINIO_BUCKET_SYNTH = os.getenv("MINIO_BUCKET_SYNTH", "synthetic")
MINIO_BUCKET_SIMS = os.getenv("MINIO_BUCKET_SIMS", "sims")

# Settings
RAG_SYNC_TIMEOUT = float(os.getenv("RAG_SYNC_TIMEOUT", "600"))
EMBED_MODEL = os.getenv("EMBED_MODEL", "intfloat/e5-base-v2")
RERANK_MODEL = os.getenv("RERANK_MODEL", "BAAI/bge-reranker-base")

