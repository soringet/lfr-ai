FROM openmc/openmc:latest

# deps python minime
RUN python3 -m pip install --no-cache-dir redis pyyaml pandas numpy minio

WORKDIR /app
# copiază doar worker + shared + configs necesare
COPY apps/workers/simulation/worker.py /app/worker.py
COPY shared /app/shared
COPY configs/simulation /app/configs/simulation

ENV REDIS_URL=redis://redis:6379
ENV MINIO_BUCKET_SIMS=sims

CMD ["python3", "/app/worker.py"]
