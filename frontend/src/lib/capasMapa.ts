import type maplibregl from 'maplibre-gl';

/*
 * Capas del estilo base que no se muestran, en cualquier tema: las paradas de
 * colectivo. Son ruido para una flota de camiones. Se filtran por clase en vez de
 * ocultar la capa entera, así el resto de los puntos de interés queda como estaba:
 * `poi_transit` sigue mostrando aeropuertos y estaciones de tren, y las capas
 * generales de POI sólo pierden los de clase `bus`.
 */
const CAPAS_POI = ['poi_r20', 'poi_r7', 'poi_r1'];
const SIN_COLECTIVO = ['!=', ['get', 'class'], 'bus'] as maplibregl.ExpressionSpecification;

/*
 * `isStyleLoaded()` da `false` mientras haya tiles pidiéndose, y en `style.load`
 * (lo único que se dispara al recargar el estilo por un cambio de tema) siempre los
 * hay: con esa guarda los cambios de paint y de filtro se perdían. Para tocar capas
 * alcanza con que el estilo exista.
 */
export function estiloCargado(mapa: maplibregl.Map): boolean {
  try {
    return Array.isArray(mapa.getStyle()?.layers);
  } catch {
    return false;
  }
}

export function quitarParadasDeColectivo(mapa: maplibregl.Map) {
  if (!estiloCargado(mapa)) return;
  if (mapa.getLayer('poi_transit')) {
    mapa.setFilter('poi_transit', ['match', ['get', 'class'], ['airport', 'rail'], true, false]);
  }
  for (const id of CAPAS_POI) {
    if (!mapa.getLayer(id)) continue;
    const original = mapa.getFilter(id);
    /* Se evita envolver dos veces el filtro si el estilo no se recargó. */
    if (JSON.stringify(original).includes('"bus"')) continue;
    const filtro = original
      ? (['all', original as maplibregl.ExpressionSpecification, SIN_COLECTIVO] as maplibregl.ExpressionSpecification)
      : SIN_COLECTIVO;
    mapa.setFilter(id, filtro);
  }
}
