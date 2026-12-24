#!/usr/bin/env bash
# Construye el índice de Photon (OpenSearch embebido) para MAPS_REGION a partir
# del volcado JSON de Argentina. Idempotente: si ya está al día no rehace nada
# (FORCE=1 rehace).
#
# NO se filtra por tipo de objeto: quedan calles, puntos de dirección con altura y
# todos los lugares (comercios, shoppings, estaciones de servicio, depósitos...).
# Idiomas del índice: español e inglés.
#
# Uso: [MAPS_REGION=argentina|cordoba] [PHOTON_HEAP=4g] scripts/mapas/preparar-photon.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
exigir_disco 4
asegurar_imagenes

DUMP="$DESCARGAS/photon-dump-argentina-1.0-latest.jsonl.zst"
[[ -f "$DUMP" ]] || { log "Falta $DUMP: corré scripts/mapas/descargar.sh primero."; exit 1; }
MARCA="$PHOTON_DIR/preparado"
if [[ -z "${FORCE:-}" && -f "$MARCA" && "$MARCA" -nt "$DUMP" ]]; then
  log "Photon ($MAPS_REGION) ya está al día. FORCE=1 para rehacer."
  exit 0
fi
rm -rf "$PHOTON_DIR"
mkdir -p "$PHOTON_DIR"
inicio=$SECONDS

filtro=(cat)
if [[ "$MAPS_REGION" == "cordoba" ]]; then
  log "Recorto el volcado a Córdoba y alrededores ($CORDOBA_BBOX)."
  filtro=(python3 -I "$REPO_DIR/scripts/mapas/filtrar_photon.py" "$CORDOBA_BBOX")
fi

log "Importo en Photon $PHOTON_VERSION (puede tardar)."
zstd -dc "$DUMP" | "${filtro[@]}" | docker run --rm -i --user "$(id -u):$(id -g)" \
  -e JAVA_TOOL_OPTIONS="-Xmx${PHOTON_HEAP:-4g}" -v "$PHOTON_DIR:/data" "$PHOTON_IMAGE" \
  import -import-file - -data-dir /data -languages es,en

touch "$MARCA"
log "Photon listo en $PHOTON_DIR ($(du -sh "$PHOTON_DIR" | cut -f1)) en $((SECONDS - inicio)) s."
