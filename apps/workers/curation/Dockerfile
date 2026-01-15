FROM python:3.11-slim
WORKDIR /app
COPY apps/workers/curation/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/workers/curation /app
COPY shared /app/shared
COPY configs /app/configs
CMD ["python","/app/worker.py"]
