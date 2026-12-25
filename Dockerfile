# syntax=docker/dockerfile:1

# ---- Stage 1: build the React SPA that FastAPI serves ----
FROM node:22-alpine AS frontend

WORKDIR /build/frontend
# Copy manifests first so the dependency layer is cached across source changes.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build


# ---- Stage 2: lo común a las dos imágenes ----
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

# psycopg2-binary ships its own libpq, so no build toolchain is needed here.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY source/ ./source/
# Sólo los scripts de operación. El simulador, el seed y sus datos van
# únicamente en la imagen `demo`, más abajo.
COPY scripts/docker_entrypoint.sh scripts/bootstrap_platform.py scripts/provision_device.py ./scripts/
COPY alembic/ ./alembic/
COPY pyproject.toml ./
# The repository ignores alembic.ini because a local one may hold credentials.
# env.py overrides sqlalchemy.url from the environment, so the example is safe.
COPY alembic.ini.example ./alembic.ini
COPY --from=frontend /build/frontend/dist ./frontend/dist

RUN useradd --create-home --uid 1001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT','8000') + '/health', timeout=3)"]

# The entrypoint migrates, optionally bootstraps and seeds, then execs the
# command it receives. Pass a command to run the simulator worker instead.
ENTRYPOINT ["/app/scripts/docker_entrypoint.sh"]


# ---- Stage 3: imagen de la demo (`--target demo`) ----
FROM base AS demo

COPY --chown=appuser:appuser scripts/simulate_trucks.py scripts/simulation_scenarios.py \
    scripts/seed_demo.py scripts/demo_history.py scripts/demo_addresses.json scripts/cordoba_route*.json ./scripts/


# ---- Stage 4: producto, sin nada de la demo ----
# Va último para que un `docker build .` sin `--target` construya el producto.
FROM base AS product
