export interface Punto {
  lat: number;
  lng: number;
}

/** Lee un par "lat, lng" como se copia de un mapa; `null` si no es válido. */
export function leerCoordenadas(texto: string): Punto | null {
  const partes = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/.exec(texto);
  if (!partes) return null;
  const lat = Number(partes[1]);
  const lng = Number(partes[2]);
  return Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? { lat, lng } : null;
}
