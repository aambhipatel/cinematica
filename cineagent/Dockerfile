FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN addgroup --system cineagent && adduser --system --ingroup cineagent cineagent

COPY pyproject.toml ./
COPY src ./src
COPY scripts/seed_sample.py scripts/serve.py ./scripts/
RUN pip install --no-cache-dir . && mkdir /app/fallback && chown -R cineagent:cineagent /app

USER cineagent
EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/readyz', timeout=3)" || exit 1

# Bound to 0.0.0.0 only inside Compose's isolated internal network (no published port).
CMD ["python", "-m", "scripts.serve"]
