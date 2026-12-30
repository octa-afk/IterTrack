/* Geocercas. Contract: source/services/geofences.py. */
import { apiRequest } from './client';
import type { Geofence, GeofenceEventPage, GeofencePayload } from './types';

const JSON_HEADERS = { 'Content-Type': 'application/json' };

/** GET /geofences — zonas de la organización, por nombre. */
export function listGeofences(): Promise<Geofence[]> {
  return apiRequest<Geofence[]>('/geofences');
}

export function createGeofence(payload: GeofencePayload): Promise<Geofence> {
  return apiRequest<Geofence>('/geofences', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
}

export function updateGeofence(id: number, payload: GeofencePayload): Promise<Geofence> {
  return apiRequest<Geofence>(`/geofences/${id}`, {
    method: 'PATCH',
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
}

export function deleteGeofence(id: number): Promise<void> {
  return apiRequest<void>(`/geofences/${id}`, { method: 'DELETE' });
}

/** GET /geofences/events — entradas y salidas desde `desde`, la más nueva primero. */
export function listGeofenceEvents(
  desde: Date,
  soloAlertas: boolean,
  limite: number,
): Promise<GeofenceEventPage> {
  const query = new URLSearchParams({
    from: desde.toISOString(),
    only_alerts: String(soloAlertas),
    limit: String(limite),
  });
  return apiRequest<GeofenceEventPage>(`/geofences/events?${query}`);
}
