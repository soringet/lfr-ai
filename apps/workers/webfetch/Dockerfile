FROM python:3.11-slim
WORKDIR /app
COPY apps/workers/webfetch/requirements.txt requirements.txt
RUN pip install --no-cache-dir torch==2.3.1 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/workers/webfetch /app/apps/workers/webfetch
COPY shared /app/shared
ENV PYTHONPATH=/app
CMD ["python","apps/workers/webfetch/worker.py"]
