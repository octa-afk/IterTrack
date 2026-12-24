#!/usr/bin/env bash
# Descarga los datos de origen (idempotente: retoma lo parcial y omite lo completo).
#   - Extracto de OpenStreetMap de Argentina (Geofabrik, ODbL), con verificación md5.
#   - Volcado JSON de Photon para Argentina (GraphHopper, datos ODbL de OSM).
# Uso: scripts/mapas/descargar.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
exigir_disco 4
mkdir -p "$DESCARGAS"
cd "$DESCARGAS"

PBF=argentina-latest.osm.pbf
log "Pido el md5 vigente de Geofabrik."
curl -fsSL -o "$PBF.md5.nuevo" "$PBF_URL.md5"
if [[ -f "$PBF" && -f "$PBF.md5" ]] && cmp -s "$PBF.md5" "$PBF.md5.nuevo"; then
  log "$PBF ya está al día."
  rm "$PBF.md5.nuevo"
else
  log "Descargo $PBF (~450 MB)."
  rm -f "$PBF"
  curl -fL --retry 5 -C - -o "$PBF.parcial" "$PBF_URL"
  mv "$PBF.parcial" "$PBF"
  mv "$PBF.md5.nuevo" "$PBF.md5"
fi
esperado="$(cut -d' ' -f1 "$PBF.md5")"
real="$(md5sum "$PBF" | cut -d' ' -f1)"
[[ "$esperado" == "$real" ]] || { log "md5 de $PBF no coincide: lo borro."; rm -f "$PBF" "$PBF.md5"; exit 1; }
log "$PBF verificado."

DUMP=photon-dump-argentina-1.0-latest.jsonl.zst
remoto="$(curl -fsSI "$PHOTON_DUMP_URL" | tr -d '\r' | awk 'tolower($1)=="content-length:"{print $2}')"
local_bytes="$(stat -c %s "$DUMP" 2>/dev/null || echo 0)"
if [[ "$remoto" == "$local_bytes" ]]; then
  log "$DUMP ya está completo."
else
  log "Descargo $DUMP ($((remoto / 1024 / 1024)) MB)."
  curl -fL --retry 5 -C - -o "$DUMP" "$PHOTON_DUMP_URL"
fi
zstd -tq "$DUMP" && log "$DUMP íntegro."
log "Listo. Atribución obligatoria: © OpenStreetMap contributors (ODbL)."
