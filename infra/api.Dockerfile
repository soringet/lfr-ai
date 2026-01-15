FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY . /app

# Instalează ce e în requirements.txt dacă există,
# DAR instalează oricum și dependențele minime pentru API:
RUN if [ -f /app/requirements.txt ]; then \
        pip install --no-cache-dir -r /app/requirements.txt ; \
    fi && \
    pip install --no-cache-dir fastapi uvicorn redis "pydantic[dotenv]" numpy

ENV PORT=8080

# log-level=debug ca să vedem stacktrace complet dacă mai pică
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--log-level", "debug"]
