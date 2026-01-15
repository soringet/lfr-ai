FROM python:3.11-slim
WORKDIR /app
COPY apps/workers/rag/requirements.txt requirements.txt
RUN pip install --no-cache-dir torch==2.3.1 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/workers/rag /app
COPY shared /app/shared
COPY configs /app/configs

ENV EMBED_MODEL=intfloat/e5-base-v2 \
  PYTHONPATH=/app
CMD ["python","worker.py"]
