# Single-service image for Railway: Next.js web (public, $PORT) + FastAPI (private, 127.0.0.1).
# Railway auto-detects this file at the repo root. Mount a volume at /data.
# (apps/api/Dockerfile and apps/web/Dockerfile remain for a two-service setup.)

# ---- build the web app (Next.js standalone) ----
FROM node:24-slim AS web
WORKDIR /repo
COPY package.json package-lock.json ./
COPY apps/web/package.json apps/web/
RUN npm ci
COPY apps/web apps/web
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build -w apps/web

# ---- runtime: node + Python 3.12 (alloy-sdk needs exactly 3.12) ----
FROM node:24-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python UV_LINK_MODE=copy \
    NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 \
    PYTHONUNBUFFERED=1 DATA_DIR=/data
# fonts for the annotated evidence photos
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY apps/api/requirements.txt api/requirements.txt
RUN uv venv --python 3.12 /opt/venv && uv pip install --python /opt/venv/bin/python -r api/requirements.txt
COPY apps/api/app api/app
COPY --from=web /repo/apps/web/.next/standalone web/
COPY --from=web /repo/apps/web/.next/static web/apps/web/.next/static
COPY --from=web /repo/apps/web/public web/apps/web/public
COPY deploy/start.sh /srv/start.sh
# Whatever start command Railway has saved (none, `npm start`, or
# `npm start --workspace=@alloyed-forces/web` from its old Node auto-build), it ends up in start.sh.
COPY deploy/package.json /srv/package.json
COPY deploy/runtime/package.json /srv/runtime/package.json
CMD ["bash", "/srv/start.sh"]
