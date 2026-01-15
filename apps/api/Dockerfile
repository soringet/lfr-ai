FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# Copy only requirements first for better layer caching
COPY apps/api/requirements.txt /app/apps/api/requirements.txt

# Install torch CPU version first to avoid huge CUDA binaries
RUN pip install --no-cache-dir torch==2.3.1 --index-url https://download.pytorch.org/whl/cpu

# Install remaining dependencies
RUN pip install --no-cache-dir -r /app/apps/api/requirements.txt

# Copy the rest of the application code
COPY . /app

CMD ["uvicorn", "apps.api.app:app", "--host", "0.0.0.0", "--port", "8080"]
