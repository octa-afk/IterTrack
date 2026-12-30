/*
 * Types mirroring the FastAPI contract:
 *   - source/schemas/auth.py   -> UserCreate, UserResponse, Token
 *   - source/schemas/truck.py  -> Truck shape
 *   - source/models/truck.py   -> Truck, TrackingPoint ORM columns
 *
 * These are the single source of truth for the typed API client. Keep them in
 * sync with the backend schemas when the contract changes.
 */

// ---- Auth (source/schemas/auth.py) ----

export interface UserCreate {
  username: string;
  email: string;
  full_name: string;
  password: string;
  invitation_code: string;
}

export interface UserResponse {
  id: number;
  username: string;
  email: string;
  full_name: string;
  disabled: boolean;
  /** `platform_admin` | `org_admin` | `member`. Decide si se ofrecen acciones. */
  role: string;
  organization_id: number;
}

export interface Token {
  access_token: string;
  token_type: string;
}

// ---- Organización (source/schemas/organization.py) ----

export interface Organization {
  id: number;
  name: string;
  invitation_code: string;
  invitation_expires_at: string | null;
  invitation_revoked_at: string | null;
  /** Lo calcula el servidor: ni revocada ni vencida. */
  invitation_active: boolean;
}

/** GET/PATCH /organizations/{id}/settings. */
export interface OrganizationSettings {
  speed_limit_kmh: number;
  /** Minutos sin reportar para marcar un camión sin señal. */
  stale_after_min: number;
  /** Debajo de esta velocidad (km/h) el camión se considera detenido. */
  idle_below_kmh: number;
}

export interface Member {
  id: number;
  username: string;
  full_name: string;
  email: string;
  role: string;
  disabled: boolean;
}

/** PATCH /organizations/{id}/members/{user_id}: sólo viaja lo que cambia. */
export interface MemberChanges {
  role?: 'org_admin' | 'member';
  disabled?: boolean;
}

// ---- Trucks (source/schemas/truck.py + source/models/truck.py) ----

/**
 * GET /trucks returns the ORM rows. `active` is the fleet-lifecycle flag: an
 * inactive truck keeps its history but the backend rejects new GPS reports.
 */
export interface Truck {
  id: number;
  plate: string;
  active: boolean;
}

/** A stored tracking point, as returned by /location and /iter. */
export interface TrackingPoint {
  id: number;
  truck_id: number;
  lat: number;
  long: number;
  speed: number;
  heading: number;
  timestamp: string;
  recorded_at: string;
  received_at: string;
}

/**
 * GET /trucks/live: cada camión con su último punto medido.
 *
 * Velocidad y rumbo son los que informó el equipo y `status` lo calcula el
 * servidor con su reloj. Un camión que nunca reportó trae la posición en null.
 */
export interface TruckLive {
  id: number;
  plate: string;
  active: boolean;
  lat: number | null;
  lng: number | null;
  speed: number | null;
  heading: number | null;
  recorded_at: string | null;
  status: 'move' | 'idle' | 'stop' | 'alert';
}

/**
 * Public configuration served by GET /config.
 *
 * `demo.enabled` is decided by the deployment, not by the build: the same image
 * runs a real customer without the demo button.
 */
export interface DemoConfig {
  enabled: boolean;
  username?: string;
  password?: string;
}

/** Servidor MCP del despliegue; `url` es null si está apagado. */
export interface McpConfig {
  enabled: boolean;
  url: string | null;
}

export interface ClientConfig {
  demo: DemoConfig;
  /** Opcionales: una API anterior no los envía. */
  mcp?: McpConfig;
  google?: { enabled: boolean };
}

/** GET /auth/google — la cuenta de Google vinculada, para mostrarla. */
export interface GoogleStatus {
  linked: boolean;
  email: string | null;
}

// ---- Aplicaciones conectadas por OAuth (odd/tasks/mcp-oauth.md) ----

/** GET /oauth/consent */
export interface OAuthConsent {
  /** Lo declara la propia aplicación. */
  client_name: string;
  redirect_host: string;
  username: string;
  full_name: string;
  organization: string;
}

/** POST /oauth/consent */
export interface OAuthDecision {
  redirect_to: string;
}

/** GET /oauth/applications */
export interface OAuthApplication {
  id: number;
  client_name: string;
  connected_at: string;
  last_used_at: string | null;
}


// ---- Destinos y viajes (source/schemas/destination.py) ----

export interface Charger {
  id: number;
  name: string;
  contact: string | null;
  active: boolean;
}

export interface Depot {
  id: number;
  name: string;
  lat: number;
  lng: number;
  radius_m: number;
}

/** POST /depots; PATCH /depots/{id} manda sólo lo que cambia. */
export type DepotPayload = Omit<Depot, 'id'>;

export interface TripStop {
  id: number;
  seq: number;
  address: string;
  lat: number | null;
  lng: number | null;
  geo_source: string | null;
  geo_confidence: number | null;
  needs_review: boolean;
  receiver: string | null;
  status: string;
}

export interface Trip {
  id: number;
  charger_id: number;
  truck_id: number | null;
  driver_name: string | null;
  departure_at: string;
  depot_id: number | null;
  status: string;
  external_ref: string | null;
  notes: string | null;
  created_at: string;
  stops: TripStop[];
}

/** Destino que se manda al crear un viaje o al sumarle una parada. */
export interface TripStopPayload {
  address: string;
  receiver?: string | null;
  /** Si el destino se eligió de las sugerencias, llegan resueltas. */
  lat?: number;
  lng?: number;
}

/** PUT /trips/{id}/stops/order: todas las paradas `pending`, en el orden nuevo. */
export interface TripStopOrderPayload {
  stop_ids: number[];
}

export interface TripCreatePayload {
  charger_id: number;
  departure_at: string;
  truck_id?: number | null;
  depot_id?: number | null;
  driver_name?: string | null;
  external_ref?: string | null;
  stops: TripStopPayload[];
}

/** GET /trips/{id}/route — ruta por calles del tramo que falta. */
export interface TripRoute {
  trip_id: number;
  /** Parada a la que apunta el tramo: el viaje es secuencial. */
  stop_id: number;
  stop_seq: number;
  provider: string;
  distance_m: number;
  duration_s: number;
  /** Pares [lat, lng] en orden de recorrido, listos para dibujar. */
  geometry: [number, number][];
}

/* Reportes. Contract: source/schemas/report.py. */
export interface PositionRow {
  id: number;
  truck_id: number;
  plate: string;
  recorded_at: string;
  lat: number;
  long: number;
  speed: number;
  heading: number;
}

export interface PositionsReport {
  items: PositionRow[];
  truncated: boolean;
}

export interface DriveRow {
  truck_id: number;
  plate: string;
  start_at: string;
  end_at: string;
  duration_s: number;
  distance_m: number;
  avg_speed_kmh: number;
  max_speed_kmh: number;
  start_lat: number;
  start_long: number;
  end_lat: number;
  end_long: number;
}

export interface StopRow {
  truck_id: number;
  plate: string;
  start_at: string;
  end_at: string;
  duration_s: number;
  lat: number;
  long: number;
}

export interface SummaryRow {
  truck_id: number;
  plate: string;
  points: number;
  first_at: string | null;
  last_at: string | null;
  distance_m: number;
  avg_speed_kmh: number;
  max_speed_kmh: number;
  moving_s: number;
  stopped_s: number;
  drives: number;
  stops: number;
}

export interface LogRow {
  at: string;
  device: string;
  plate: string | null;
  result: 'accepted' | 'rejected';
  reason: string | null;
  /** Mensaje crudo del equipo: sólo llega para `platform_admin`. */
  data?: string;
}

export interface LogsReport {
  items: LogRow[];
  truncated: boolean;
}

// ---- Geocercas (source/schemas/geofence.py) ----

export interface Geofence {
  id: number;
  name: string;
  lat: number;
  lng: number;
  radius_m: number;
  alert_on_exit: boolean;
  alert_on_enter: boolean;
  /** Hora local `HH:MM:SS`; las dos en null = todo el día. */
  alert_from: string | null;
  alert_to: string | null;
  /** Camiones vigilados; null = toda la flota. */
  truck_ids: number[] | null;
  enabled: boolean;
}

/** POST /geofences; PATCH /geofences/{id} acepta los mismos campos. */
export type GeofencePayload = Omit<Geofence, 'id' | 'enabled'>;

/** Una entrada o salida, con los datos que tenía la zona en ese momento. */
export interface GeofenceEvent {
  id: number;
  geofence_id: number | null;
  geofence_name: string;
  geofence_alert_from: string | null;
  geofence_alert_to: string | null;
  truck_id: number;
  plate: string;
  kind: 'enter' | 'exit';
  is_alert: boolean;
  /** Cuándo pasó según el equipo, y cuándo lo supo el servidor. */
  occurred_at: string;
  detected_at: string;
}

export interface GeofenceEventPage {
  total: number;
  items: GeofenceEvent[];
}
