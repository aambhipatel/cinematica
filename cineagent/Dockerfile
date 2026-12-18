FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN addgroup --system cineagent && adduser --system --ingroup cineagent cineagent

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . && chown -R cineagent:cineagent /app

USER cineagent
EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/healthz', timeout=3)" || exit 1

# Bound to 0.0.0.0 only inside Compose's isolated internal network (no published port).
CMD ["uvicorn", "cineagent.channels.http:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]
