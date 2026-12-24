FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN addgroup --system abundance \
    && adduser --system --ingroup abundance --home /nonexistent abundance

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir --no-deps .

COPY backend_server.py scholar_server.py ./
COPY data/sample.jsonl data/catalog.jsonl.xz data/rag-sample.jsonl ./data/
ENV SCHOLAR_CACHE_DIR=/app/scholar-cache ABUNDANCE_BIND_HOST=0.0.0.0
RUN mkdir -p "$SCHOLAR_CACHE_DIR" && chown abundance:abundance "$SCHOLAR_CACHE_DIR"

USER abundance
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# This entrypoint disables raw URL access logs and logs route templates instead.
CMD ["python", "backend_server.py"]
