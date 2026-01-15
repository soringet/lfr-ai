FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*
COPY apps/workers/training/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/workers/training /app
COPY shared /app/shared
COPY configs /app/configs
CMD ["python","worker.py"]
