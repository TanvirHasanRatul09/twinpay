# Web-only demonstration: the final image has no Node runtime or SMS worker process.
FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run typecheck && node node_modules/vite/bin/vite.js build --configLoader bundle

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/twinpay/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=frontend /build/frontend/dist /srv/twinpay/frontend/dist
CMD ["sh", "-c", "uvicorn app.render_demo:app --host 0.0.0.0 --port ${PORT:-10000} --no-access-log"]
