FROM python:3.11-slim
WORKDIR /app
COPY apps/workers/ingestion/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/workers/ingestion /app
COPY shared /app/shared
COPY configs /app/configs
CMD ["python","worker.py"]
