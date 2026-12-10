# One image for every Python service. The command in docker-compose.yml picks the role.
# CPU-only PyTorch keeps the image small (about 1 GB instead of 4 GB with CUDA).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models \
    TOKENIZERS_PARALLELISM=false

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 \
    && pip install -r requirements.txt

COPY app ./app


RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /models /data/state \
    && chown -R appuser:appuser /models /data /app
USER 10001

EXPOSE 8000
CMD ["uvicorn", "app.services.gateway:app", "--host", "0.0.0.0", "--port", "8000"]
