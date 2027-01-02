import { useSyncExternalStore } from 'react';
import type { Map as LeafletMap } from 'leaflet';
import type { Map as MaplibreMap } from 'maplibre-gl';

/*
 * Puente mínimo entre `MapView` y cualquier componente que necesite proyectar
 * coordenadas (por ejemplo, para colgar una tarjeta al lado del camión).
 *
 * El mapa lo monta el layout y vive una sola vez, así que alcanza con un
 * registro de módulo: no hay más de un mapa en pantalla y el que se desmonta
 * limpia la referencia.
 */
let actual: LeafletMap | null = null;
const oyentes = new Set<() => void>();

export function registrarMapa(map: LeafletMap | null): void {
  actual = map;
  oyentes.forEach((oyente) => oyente());
}

function suscribirMapa(oyente: () => void): () => void {
  oyentes.add(oyente);
  return () => {
    oyentes.delete(oyente);
  };
}

/** El mapa como estado: se carga aparte y puede aparecer después que la sección. */
export function useMapa(): LeafletMap | null {
  return useSyncExternalStore(suscribirMapa, mapaActual);
}

export function mapaActual(): LeafletMap | null {
  return actual;
}

/*
 * El mapa base de MapLibre, para tomar una captura de su canvas (ver
 * `lib/fondoMapa.ts`). Se registra aparte del de Leaflet porque ése no expone
 * el canvas WebGL.
 */
let base: MaplibreMap | null = null;

export function registrarBase(map: MaplibreMap | null): void {
  base = map;
}

export function baseActual(): MaplibreMap | null {
  return base;
}
