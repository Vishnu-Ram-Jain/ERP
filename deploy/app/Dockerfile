# One image of the ERP: the screens, the API and the printer of invoice PDFs, always of the same version.
# Built from the root of the repository:  docker build -f deploy/app/Dockerfile -t erp:<version> .
FROM node:22-bookworm-slim AS screens
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /app
COPY backend/requirements.txt ./
# libatomic1: the program that installs the PDF printer does not start without it on this small system.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
 && pip install --no-cache-dir -r requirements.txt \
 && python -m playwright install --with-deps --only-shell chromium \
 && pip uninstall -y -q pip \
 && rm -rf /var/lib/apt/lists/*
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY --from=screens /src/dist ./screens
ARG VERSION=development
ENV ENVIRONMENT=production SCREENS_DIR=/app/screens STORAGE_DIR=/files WHATSAPP_RENDER_BASE_URL=http://127.0.0.1:8000 ERP_VERSION=$VERSION HOME=/tmp
RUN useradd --uid 10001 --no-create-home erp && mkdir /files && chown erp /files
USER erp
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=4 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
# One process: the WhatsApp queue and the PDF printer live in it. Reports run in a second container of this image (instance/compose.yml).
# Only the gateway may say who the visitor is.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"${GATEWAY_ADDRESS:-127.0.0.1}\" --no-server-header"]
