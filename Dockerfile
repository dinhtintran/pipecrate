# PipeCrate image. Built from the repository root by deploy/compose.yaml.
FROM node:22.21.0-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
COPY docs/guide /docs/guide
RUN npm run build

FROM python:3.13.9-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 RUNTIME_WEB_DIR=/app/web \
    RUNTIME__DLTHUB_TELEMETRY=false
RUN useradd --create-home --uid 10001 pipecrate
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install . && rm -rf src
COPY --from=web /web/dist /app/web
USER pipecrate
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"]
CMD ["pipecrate", "serve"]
