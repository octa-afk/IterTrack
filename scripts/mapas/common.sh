#!/usr/bin/env bash
# Variables y utilidades compartidas por los scripts de mapas propios.
# Se carga con `source`, no se ejecuta.

set -euo pipefail

# Los datos pesados viven FUERA del repo.
MAPS_DATA_DIR="${MAPS_DATA_DIR:-$HOME/mapas-itertrack}"
# Alcance a preparar: argentina (objetivo, los camiones operan en todo el país)
# o cordoba (recorte chico, para pruebas rápidas).
MAPS_REGION="${MAPS_REGION:-argentina}"

# Versiones fijadas (ver docs/MAPAS-PROPIOS.md antes de cambiarlas).
OSRM_IMAGE="${OSRM_IMAGE:-ghcr.io/project-osrm/osrm-backend:v26.11.0-debian}"
PHOTON_VERSION="1.3.0"
PHOTON_IMAGE="itertrack-photon:${PHOTON_VERSION}"
HERRAMIENTAS_IMAGE="itertrack-mapas-herramientas:1"

# Recorte de Córdoba: provincia completa (lon -65.8..-61.8, lat -35.0..-29.5)
# más ~20-30 km de margen, para que una ruta que sale de la provincia por la
# ruta nacional siga resolviendo. Formato osmium: minlon,minlat,maxlon,maxlat.
CORDOBA_BBOX="${CORDOBA_BBOX:--66.1,-35.3,-61.5,-29.2}"

PBF_URL="https://download.geofabrik.de/south-america/argentina-latest.osm.pbf"
PHOTON_DUMP_URL="https://download1.graphhopper.com/public/south-america/argentina/photon-dump-argentina-1.0-latest.jsonl.zst"

DESCARGAS="$MAPS_DATA_DIR/descargas"
OSRM_DIR="$MAPS_DATA_DIR/osrm/$MAPS_REGION"
PHOTON_DIR="$MAPS_DATA_DIR/photon/$MAPS_REGION"

# Raíz del repo, para ubicar los Dockerfile.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

case "$MAPS_REGION" in
  cordoba | argentina) ;;
  *) echo "MAPS_REGION debe ser 'argentina' o 'cordoba' (recibí '$MAPS_REGION')." >&2; exit 2 ;;
esac

log() { printf '[mapas] %s\n' "$*"; }

# Aborta si el disco de los datos tiene menos de N GB libres.
exigir_disco() {
  local minimo_gb="${1:-4}" libre_kb
  mkdir -p "$MAPS_DATA_DIR"
  libre_kb="$(df --output=avail -k "$MAPS_DATA_DIR" | tail -1 | tr -d ' ')"
  if (( libre_kb < minimo_gb * 1024 * 1024 )); then
    log "Quedan menos de ${minimo_gb} GB libres en el disco de $MAPS_DATA_DIR. Aborto."
    exit 3
  fi
}

# Corre una herramienta en el contenedor con los datos montados en /datos.
herramientas() {
  docker run --rm --user "$(id -u):$(id -g)" -v "$MAPS_DATA_DIR:/datos" \
    "$HERRAMIENTAS_IMAGE" "$@"
}

asegurar_imagenes() {
  if ! docker image inspect "$HERRAMIENTAS_IMAGE" >/dev/null 2>&1; then
    log "Construyo la imagen de herramientas ($HERRAMIENTAS_IMAGE)."
    docker build -q -t "$HERRAMIENTAS_IMAGE" -f "$REPO_DIR/docker/mapas/herramientas.Dockerfile" "$REPO_DIR/docker/mapas"
  fi
  if ! docker image inspect "$PHOTON_IMAGE" >/dev/null 2>&1; then
    log "Construyo la imagen de Photon ($PHOTON_IMAGE)."
    docker build -q -t "$PHOTON_IMAGE" -f "$REPO_DIR/docker/mapas/photon.Dockerfile" "$REPO_DIR/docker/mapas"
  fi
}
