# Herramientas de preparación de mapas (osmium, zstd, python). Solo se usa al
# preparar los datos; no corre en producción.
FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends osmium-tool zstd bzip2 python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/*
