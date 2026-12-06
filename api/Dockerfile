# For later use (Docker is not required for development - see Makefile target `api`).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/srv/.cache/huggingface
WORKDIR /srv

COPY api/requirements.txt ./requirements.txt
COPY nlp/requirements*.txt ./nlp/
RUN pip install -r requirements.txt && \
    pip install -r nlp/requirements-torch.txt && \
    pip install -r nlp/requirements.txt

COPY api/app ./app
COPY nlp ./nlp

# never run as root
RUN useradd --system --uid 10001 api && chown -R api /srv
USER api

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
