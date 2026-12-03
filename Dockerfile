# ArtBrief: one image = FastAPI backend + built React SPA.
# Target: AWS App Runner (linux/amd64). Bedrock credentials come from the
# App Runner *instance role* at runtime; nothing secret is baked in here.

# ---------- stage 1: build the React app ----------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- stage 2: Python runtime ----------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # App Runner's filesystem is writable but ephemeral: sessions live for the
    # life of the instance, which is enough for a review session.
    STATE_DIR=/tmp/artbrief \
    STATIC_DIR=/app/frontend/dist \
    LLM_PROVIDER=bedrock \
    AWS_REGION=us-east-1 \
    PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY backend/ backend/
COPY data/ data/
# eval/ holds the replay fixtures (offline demo fallback) and the eval harness
COPY eval/ eval/
COPY --from=web /web/dist frontend/dist

RUN useradd --create-home --uid 10001 app && mkdir -p /tmp/artbrief && chown app /tmp/artbrief
USER app

EXPOSE 8080
# One worker on purpose: an agent run executes in a background thread and its
# live events sit in an in-process dict (store.LIVE) that the SSE stream reads.
# Multiple workers would split a session's run from its stream.
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
