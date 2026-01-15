FROM python:3.11-slim
RUN pip install --no-cache-dir pandas numpy redis minio
WORKDIR /app
COPY apps/workers/synthdata/worker.py /app/worker.py
COPY shared /app/shared
ENV REDIS_URL=redis://redis:6379
ENV MINIO_BUCKET_PROCESSED=processed
ENV MINIO_BUCKET_SYNTH=synthetic
ENV SYNTH_INPUT_OBJECT=tables/lfr_parameters.csv
CMD ["python","/app/worker.py"]
