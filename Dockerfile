FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /srv/backend
ENV PYTHONUNBUFFERED=1 WEB_DIST=/srv/web UPLOAD_DIR=/data/uploads DATABASE_URL=sqlite:////data/reachall.db
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=web /web/dist /srv/web
RUN useradd -r app && mkdir -p /data/uploads && chown -R app /data
USER app
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:%s/api/health'%__import__('os').environ.get('PORT','8000'))"
# One worker on purpose: the demo clock and the delivery loop live inside the process.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
