import { useCallback, useSyncExternalStore } from 'react';
import { getTripRoute, listTrips } from '../api/destinations';
import type { Trip } from '../api/types';
import { indiceMasCercano, largoGeometria } from '../lib/route';
import { POLL_MS } from '../lib/trucks';
import { iniciarPolling, type Polling } from './polling';

/*
 * Viaje abierto y ruta hasta la próxima parada de un camión, compartidos.
 *
 * El mapa y el panel del camión necesitan lo mismo. Antes cada uno tenía su
 * polling: `listTrips` dos veces cada 3 s y la ruta (una consulta al proveedor
 * de ruteo) pedida dos veces por cada parada. Ahora hay un seguimiento por
 * camión, que existe mientras alguien lo mire y se apaga solo después.
 */

export interface RutaViaje {
  /** Geometría [lat, lng] hasta la próxima parada. */
  geometry: [number, number][];
  distance: number;
  duration: number;
  stopId: number;
  stopSeq: number;
  /** Largo de `geometry` en metros, para escalar distancia y tiempo restantes. */
  total: number;
}

export interface EstadoViaje {
  /** Ya llegó la primera respuesta de viajes. */
  cargado: boolean;
  /** Viaje abierto (`planned`/`in_progress`); `null` si no tiene. */
  viaje: Trip | null;
  /** Última ruta buena; se conserva mientras se pide una nueva. */
  ruta: RutaViaje | null;
  /** El último pedido de ruta falló o no hay proveedor de ruteo. */
  sinRuta: boolean;
}

export interface Seguimiento {
  subscribe(listener: () => void): () => void;
  getSnapshot(): EstadoViaje;
  /** El camión se alejó de la ruta: hay que pedirla de nuevo desde donde está. */
  solicitarRuta(): void;
  /** El viaje se acaba de editar acá: consultar ya, sin esperar al próximo latido. */
  refrescar(): void;
}

/*
 * Espera tras un fallo del proveedor de ruteo. Sin esto un proveedor caído se
 * consulta en cada latido, lo que agrava el problema en vez de resolverlo.
 */
const REINTENTO_RUTA_MS = 15_000;

const INICIAL: EstadoViaje = { cargado: false, viaje: null, ruta: null, sinRuta: false };

/*
 * Cuánto se conserva el último estado de un camión después de que nadie lo mira.
 * Volver a elegirlo dentro de ese plazo muestra enseguida el viaje y la ruta que
 * ya se tenían (el polling arranca de nuevo y los refresca) en vez de empezar de
 * cero y esperar al proveedor de ruteo otra vez.
 */
const CONSERVAR_MS = 60_000;

const seguimientos = new Map<number, Seguimiento>();

/** Próxima parada con coordenada: a la que apunta la ruta, como en el backend. */
function destinoDe(viaje: Trip) {
  return viaje.stops.find(
    (stop) => stop.status === 'pending' && stop.lat !== null && stop.lng !== null,
  );
}

/** Firma del viaje: si cambia, hay que redibujar paradas (nuevas, movidas o reordenadas). */
function firmaDe(viaje: Trip): string {
  return `${viaje.id}|${viaje.stops
    .map((stop) => `${stop.id}:${stop.seq}:${stop.status}:${stop.lat}:${stop.lng}`)
    .join(',')}`;
}

/*
 * Firma de la ruta: la próxima parada y lo que ya se recorrió. Sumar un destino
 * al final o reordenar los de atrás no cambia el tramo, así que no se vuelve a
 * pedir al proveedor.
 */
function firmaRutaDe(viaje: Trip): string {
  const destino = destinoDe(viaje);
  const avance = viaje.stops
    .filter((stop) => stop.status !== 'pending')
    .map((stop) => `${stop.id}:${stop.status}`)
    .sort()
    .join(',');
  return `${viaje.id}|${destino?.id}:${destino?.lat}:${destino?.lng}|${avance}`;
}

function crearSeguimiento(truckId: number): Seguimiento {
  const listeners = new Set<() => void>();
  let estado = INICIAL;
  let polling: Polling | null = null;
  let firma = '';
  let firmaRuta = '';
  let hayQuePedir = false;
  let reintentarEn = 0;
  let olvidar: number | undefined;

  const publicar = (nuevo: EstadoViaje) => {
    if (
      nuevo.cargado === estado.cargado &&
      nuevo.viaje === estado.viaje &&
      nuevo.ruta === estado.ruta &&
      nuevo.sinRuta === estado.sinRuta
    ) {
      return;
    }
    estado = nuevo;
    listeners.forEach((listener) => listener());
  };

  async function latido() {
    const viajes = await listTrips(truckId).catch(() => null);
    if (viajes === null) return;

    const activo = viajes.find(
      (viaje) => viaje.status === 'planned' || viaje.status === 'in_progress',
    );
    if (!activo) {
      firma = '';
      firmaRuta = '';
      hayQuePedir = false;
      publicar({ cargado: true, viaje: null, ruta: null, sinRuta: false });
      return;
    }

    let { ruta, sinRuta } = estado;
    let viaje = estado.viaje;
    /* La ruta apunta a la primera parada pendiente, como el backend. */
    const destino = destinoDe(activo);
    const nuevaFirma = firmaDe(activo);
    if (nuevaFirma !== firma) {
      firma = nuevaFirma;
      viaje = activo;
      /* El trazo anterior no se conserva si su parada sigue pendiente pero ya no es la
         próxima (reordenaron, o se ubicó una anterior) o si la quitaron del viaje. */
      const anterior = estado.ruta;
      const suParada = anterior && activo.stops.find((stop) => stop.id === anterior.stopId);
      const descartar =
        !!anterior &&
        anterior.stopId !== destino?.id &&
        (!suParada || suParada.status === 'pending');
      /* Quitar una parada renumera las demás: el trazo sirve, cambia su número. */
      const provisoria = descartar
        ? null
        : anterior && anterior.stopId === destino?.id && anterior.stopSeq !== destino.seq
          ? { ...anterior, stopSeq: destino.seq }
          : anterior;
      ruta = provisoria;
      const nuevaFirmaRuta = firmaRutaDe(activo);
      if (nuevaFirmaRuta !== firmaRuta) {
        firmaRuta = nuevaFirmaRuta;
        ruta = null;
        sinRuta = false;
        hayQuePedir = true;
        reintentarEn = 0;
      }
      /* Las paradas ya están: se publican ahora y no después de la ruta. Pedirla al
         proveedor de ruteo es lo lento (puede tardar segundos) y el panel del camión
         no tiene por qué esperarla para mostrar el viaje. */
      publicar({ cargado: true, viaje, ruta: provisoria, sinRuta: estado.sinRuta });
    }

    if (!destino) {
      hayQuePedir = false;
      ruta = null;
    } else if (hayQuePedir && Date.now() >= reintentarEn) {
      const nueva = await getTripRoute(activo.id).catch(() => null);
      if (nueva && nueva.geometry.length > 1) {
        /* Se corta en la parada: nunca se dibuja un tramo que la saltee. */
        const corte = indiceMasCercano(nueva.geometry, destino.lat!, destino.lng!);
        const geometry = nueva.geometry.slice(0, corte + 1);
        ruta = {
          geometry,
          distance: nueva.distance_m,
          duration: nueva.duration_s,
          stopId: nueva.stop_id,
          stopSeq: nueva.stop_seq,
          total: largoGeometria(geometry),
        };
        sinRuta = false;
        hayQuePedir = false;
      } else {
        sinRuta = true;
        reintentarEn = Date.now() + REINTENTO_RUTA_MS;
      }
    }

    publicar({ cargado: true, viaje, ruta, sinRuta });
  }

  const seguimiento: Seguimiento = {
    subscribe(listener) {
      listeners.add(listener);
      if (listeners.size === 1) {
        window.clearTimeout(olvidar);
        seguimientos.set(truckId, seguimiento);
        polling = iniciarPolling(latido, POLL_MS);
      }
      return () => {
        listeners.delete(listener);
        if (listeners.size > 0) return;
        polling?.detener();
        polling = null;
        /* Se conserva un rato por si se vuelve a elegir el camión. */
        window.clearTimeout(olvidar);
        olvidar = window.setTimeout(() => {
          if (listeners.size === 0 && seguimientos.get(truckId) === seguimiento) {
            seguimientos.delete(truckId);
          }
        }, CONSERVAR_MS);
      };
    },
    getSnapshot: () => estado,
    solicitarRuta() {
      if (hayQuePedir) return;
      hayQuePedir = true;
      polling?.ahora();
    },
    refrescar() {
      polling?.ahora();
    },
  };
  return seguimiento;
}

/** El seguimiento del camión: el mismo objeto para todos los que lo miran. */
export function seguimientoDe(truckId: number): Seguimiento {
  let seguimiento = seguimientos.get(truckId);
  if (!seguimiento) {
    seguimiento = crearSeguimiento(truckId);
    seguimientos.set(truckId, seguimiento);
  }
  return seguimiento;
}

/** Consulta ya el viaje de un camión, si alguien lo está mirando. */
export function refrescarSeguimiento(truckId: number): void {
  seguimientos.get(truckId)?.refrescar();
}

const sinSuscripcion = () => () => {};

/** Estado del viaje del camión para un componente; `null` sin camión. */
export function useSeguimientoViaje(truckId: number | null): EstadoViaje | null {
  const seguimiento = truckId === null ? null : seguimientoDe(truckId);
  const subscribe = useCallback(
    (listener: () => void) => (seguimiento ? seguimiento.subscribe(listener) : sinSuscripcion()),
    [seguimiento],
  );
  const getSnapshot = useCallback(
    () => (seguimiento ? seguimiento.getSnapshot() : null),
    [seguimiento],
  );
  return useSyncExternalStore(subscribe, getSnapshot);
}
