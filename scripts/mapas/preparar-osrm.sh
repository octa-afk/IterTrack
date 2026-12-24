#!/usr/bin/env bash
# Prepara los datos de OSRM (algoritmo MLD) para MAPS_REGION. Idempotente:
# si ya están al día respecto del .pbf descargado, no rehace nada (FORCE=1 rehace).
#
#   1. Si la región es `cordoba`, recorta el .pbf a CORDOBA_BBOX (osmium).
#   2. Prefiltra a lo que OSRM usa (red vial, ferris, barreras, restricciones de
#      giro). Esto SOLO afecta a OSRM: el geocodificador no se filtra por tipo.
#   3. osrm-extract + osrm-partition + osrm-customize con el perfil elegido.
#
# Uso: [MAPS_REGION=argentina|cordoba] [OSRM_PROFILE=camion|auto] scripts/mapas/preparar-osrm.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
OSRM_PROFILE="${OSRM_PROFILE:-camion}"
exigir_disco 4
asegurar_imagenes

ORIGEN="$DESCARGAS/argentina-latest.osm.pbf"
[[ -f "$ORIGEN" ]] || { log "Falta $ORIGEN: corré scripts/mapas/descargar.sh primero."; exit 1; }

mkdir -p "$OSRM_DIR"
BASE="$OSRM_DIR/mapa"
MARCA="$OSRM_DIR/preparado-$OSRM_PROFILE"
if [[ -z "${FORCE:-}" && -f "$MARCA" && "$MARCA" -nt "$ORIGEN" && -f "$BASE.osrm.mldgr" ]]; then
  log "OSRM ($MAPS_REGION, perfil $OSRM_PROFILE) ya está al día. FORCE=1 para rehacer."
  exit 0
fi
rm -f "$OSRM_DIR"/mapa.* "$OSRM_DIR"/preparado-*
inicio=$SECONDS

REL="${OSRM_DIR#"$MAPS_DATA_DIR"/}"
ENTRADA="/datos/descargas/argentina-latest.osm.pbf"
if [[ "$MAPS_REGION" == "cordoba" ]]; then
  log "Recorto a Córdoba y alrededores ($CORDOBA_BBOX)."
  herramientas osmium extract -b "$CORDOBA_BBOX" --overwrite -o "/datos/$REL/recorte.osm.pbf" "$ENTRADA"
  ENTRADA="/datos/$REL/recorte.osm.pbf"
fi

log "Prefiltro a la red vial (el geocodificador no se toca)."
herramientas osmium tags-filter --overwrite -o "/datos/$REL/mapa.osm.pbf" "$ENTRADA" \
  w/highway w/route=ferry n/barrier n/highway r/type=restriction r/type=restriction:hgv
rm -f "$OSRM_DIR/recorte.osm.pbf"

# Perfil: `auto` usa car.lua tal cual; `camion` lo copia con dimensiones y tope
# de velocidad de un camión (ver docs/MAPAS-PROPIOS.md).
case "$OSRM_PROFILE" in
  auto) PERFIL=/opt/car.lua ;;
  camion)
    docker run --rm --entrypoint sh -v "$OSRM_DIR:/out" --user "$(id -u):$(id -g)" "$OSRM_IMAGE" -c \
      "sed -e 's/vehicle_height = 2.0,/vehicle_height = 4.0,/' \
           -e 's/vehicle_width = 1.9,/vehicle_width = 2.6,/' \
           -e 's/vehicle_length = 4.8,/vehicle_length = 12.0,/' \
           -e 's/vehicle_weight = 2000,/vehicle_weight = 20000,/' \
           -e 's/vehicle_max_speed = nil,/vehicle_max_speed = 87,/' \
           /opt/car.lua > /out/camion.lua"
    PERFIL="/data/camion.lua" ;;
  *) log "OSRM_PROFILE debe ser 'camion' o 'auto'."; exit 2 ;;
esac

osrm() {
  docker run --rm --user "$(id -u):$(id -g)" -v "$OSRM_DIR:/data" "$OSRM_IMAGE" "$@"
}
log "osrm-extract (perfil $OSRM_PROFILE)."
osrm osrm-extract -p "$PERFIL" /data/mapa.osm.pbf
rm -f "$OSRM_DIR/mapa.osm.pbf"
log "osrm-partition."
osrm osrm-partition /data/mapa.osrm
log "osrm-customize."
osrm osrm-customize /data/mapa.osrm

touch "$MARCA"
log "OSRM listo en $OSRM_DIR ($(du -sh "$OSRM_DIR" | cut -f1)) en $((SECONDS - inicio)) s."
