FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
COPY apps/workers/normalization/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/workers/normalization/worker.py /app/worker.py
CMD ["python","/app/worker.py"]
