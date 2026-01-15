FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*
COPY apps/serving/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/serving /app
COPY shared /app/shared
COPY configs /app/configs
ENV PORT=9090 \
  PYTHONPATH=/app
CMD ["uvicorn","server:app","--host","0.0.0.0","--port","9090"]
