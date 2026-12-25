/* Destinos y viajes. Contract: source/services/destinations.py. */
import { apiRequest } from './client';
import type {
  Charger,
  Depot,
  DepotPayload,
  Trip,
  TripCreatePayload,
  TripRoute,
  TripStop,
  TripStopOrderPayload,
  TripStopPayload,
} from './types';

/** GET /chargers — dadores de carga de la organización. */
export function listChargers(): Promise<Charger[]> {
  return apiRequest<Charger[]>('/chargers');
}

/** POST /chargers — crea un dador de carga. */
export function createCharger(name: string): Promise<Charger> {
  return apiRequest<Charger>('/chargers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  });
}

/** GET /depots */
export function listDepots(): Promise<Depot[]> {
  return apiRequest<Depot[]>('/depots');
}

export function createDepot(payload: DepotPayload): Promise<Depot> {
  return apiRequest<Depot>('/depots', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function updateDepot(depotId: number, changes: Partial<DepotPayload>): Promise<Depot> {
  return apiRequest<Depot>(`/depots/${depotId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  });
}

/** GET /trips — viajes de la organización, más reciente primero. */
export function listTrips(truckId?: number): Promise<Trip[]> {
  const query = truckId === undefined ? '' : `?truck_id=${truckId}`;
  return apiRequest<Trip[]>(`/trips${query}`);
}

/** GET /trips/available-trucks — activos y sin viaje abierto. */
export function listAvailableTrucks(): Promise<{ id: number; plate: string }[]> {
  return apiRequest<{ id: number; plate: string }[]>('/trips/available-trucks');
}

/** POST /trips — importa el viaje; el backend geocodifica los destinos. */
export function createTrip(payload: TripCreatePayload): Promise<Trip> {
  return apiRequest<Trip>('/trips', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/** POST /trips/{id}/stops — agrega un destino al final de un viaje abierto. */
export function addTripStop(tripId: number, stop: TripStopPayload): Promise<Trip> {
  return apiRequest<Trip>(`/trips/${tripId}/stops`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(stop),
  });
}

/**
 * PUT /trips/{id}/stops/order — reordena las paradas pendientes. Van todas; si
 * mientras tanto cambiaron, responde 409.
 */
export function reorderTripStops(tripId: number, stopIds: number[]): Promise<Trip> {
  const payload: TripStopOrderPayload = { stop_ids: stopIds };
  return apiRequest<Trip>(`/trips/${tripId}/stops/order`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/**
 * DELETE /trips/{id}/stops/{stopId} — quita una parada pendiente. Devuelve el
 * viaje renumerado (puede quedar `done`); 409 si ya no se puede quitar.
 */
export function removeTripStop(tripId: number, stopId: number): Promise<Trip> {
  return apiRequest<Trip>(`/trips/${tripId}/stops/${stopId}`, { method: 'DELETE' });
}

/** PATCH /trips/{id}/stops/{stopId} — pin manual: devuelve la parada, no el viaje. */
export function pinTripStop(
  tripId: number,
  stopId: number,
  punto: { lat: number; lng: number },
): Promise<TripStop> {
  return apiRequest<TripStop>(`/trips/${tripId}/stops/${stopId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lat: punto.lat, lng: punto.lng }),
  });
}

/** GET /trips/{id}/route — ruta por calles desde el camión hasta las paradas. */
export function getTripRoute(tripId: number): Promise<TripRoute> {
  // Cambia con cada entrega y con cada metro del camión: nunca reusar caché.
  return apiRequest<TripRoute>(`/trips/${tripId}/route`, { cache: 'no-store' });
}

/** Un lugar real (OpenStreetMap) para elegir como destino. */
export interface DestinationSuggestion {
  /** Lugar y zona juntos, separados por coma: es lo que queda en el campo. */
  label: string;
  /** El lugar o la calle con número. */
  primary?: string;
  /** Barrio, ciudad y provincia. */
  secondary?: string;
  lat: number;
  lng: number;
}

/** GET /destinations/suggest — lugares que coinciden con lo escrito. */
export function suggestDestinations(
  q: string,
  signal?: AbortSignal,
): Promise<DestinationSuggestion[]> {
  return apiRequest<DestinationSuggestion[]>(
    `/destinations/suggest?q=${encodeURIComponent(q)}&limit=6`,
    { signal },
  );
}

/** DELETE /trips/{id} — borra el viaje y sus destinos (no se puede deshacer). */
export function deleteTrip(tripId: number): Promise<void> {
  return apiRequest<void>(`/trips/${tripId}`, { method: 'DELETE' });
}
