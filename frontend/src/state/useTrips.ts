import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import {
  addTripStop,
  createCharger,
  createTrip,
  deleteTrip,
  listChargers,
  listTrips,
  pinTripStop,
  removeTripStop,
  reorderTripStops,
} from '../api/destinations';
import { listTrucks } from '../api/trucks';
import type { Charger, Trip, TripStop, TripStopPayload } from '../api/types';
import type { StateKind } from '../components/StateIcon';
import type { Punto } from '../lib/coordenadas';
import { refrescarSeguimiento } from './seguimientoViaje';
import { useDashboard } from './useDashboard';

/*
 * Lógica compartida de Rutas: la sección de escritorio (`TripsPage`) y la
 * pantalla móvil (`MobileTripsPage`) usan el mismo estado y las mismas
 * acciones. Cada vista sólo dibuja su propio layout.
 */
export const ESTADOS: Record<string, string> = {
  planned: 'Planificado',
  in_progress: 'En curso',
  done: 'Finalizado',
  cancelled: 'Cancelado',
};

export const ICONO_ESTADO: Record<string, StateKind> = {
  planned: 'planned',
  in_progress: 'move',
  done: 'done',
  cancelled: 'cancelled',
};

export const HORA_LOCAL = (iso: string) =>
  new Date(iso).toLocaleString('es-AR', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });

const PENDIENTE_DE_UBICAR =
  'No se pudo ubicar la dirección: ese destino no sale en el mapa ni se marca solo como entregado. Resolvelo con «Ubicar» en el detalle del viaje.';

/** Resultado de enviar el formulario: el viaje y si el destino se sumó a uno que ya existía. */
export interface Envio {
  viaje: Trip;
  agregada: boolean;
}

export function valorLocalPorDefecto(): string {
  const ahora = new Date();
  ahora.setMinutes(0, 0, 0);
  ahora.setHours(ahora.getHours() + 1);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${ahora.getFullYear()}-${pad(ahora.getMonth() + 1)}-${pad(ahora.getDate())}T${pad(
    ahora.getHours(),
  )}:${pad(ahora.getMinutes())}`;
}

const estaAbierto = (trip: Trip) =>
  trip.status === 'planned' || trip.status === 'in_progress';

/* El mismo orden que `GET /trips`: salida más reciente primero. */
const porSalida = (a: Trip, b: Trip) =>
  Date.parse(b.departure_at) - Date.parse(a.departure_at) || b.id - a.id;

export function useTrips() {
  const { role, trucks: flota, verRecorrido, ready } = useDashboard();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const puedeEditar = role === 'org_admin' || role === 'platform_admin';

  const [trips, setTrips] = useState<Trip[]>([]);
  const [chargers, setChargers] = useState<Charger[]>([]);
  const [camiones, setCamiones] = useState<{ id: number; plate: string }[]>([]);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [cargando, setCargando] = useState(true);
  // Queda aunque se cierre el aviso: una lista vacía por error no es "no hay viajes".
  const [cargaFallida, setCargaFallida] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const enviandoRef = useRef(false);
  const guardandoDadorRef = useRef(false);
  const [viajeAbierto, setViajeAbierto] = useState<number | null>(null);
  const [creandoDador, setCreandoDador] = useState(false);
  const abrirDador = () => setCreandoDador(true);
  const cerrarDador = () => {
    setCreandoDador(false);
    setNuevoDador('');
  };
  const [nuevoDador, setNuevoDador] = useState('');

  const [chargerId, setChargerId] = useState('');
  // `?camion=<id>` llega desde el detalle de un camión o de un viaje: queda elegido.
  // `null` es «sin elegir todavía»; `''` es «Sin asignar», elegido a propósito.
  const [truckId, setTruckId] = useState<string | null>(() => params.get('camion'));
  const [destino, setDestino] = useState('');
  // Sugerencia elegida del listado: viaja con su coordenada ya resuelta.
  const [elegido, setElegido] = useState<{ lat: number; lng: number } | null>(null);
  // Viaje que espera la confirmación de borrado (ventana propia, no la del navegador).
  const [aBorrar, setABorrar] = useState<number | null>(null);
  const [borrando, setBorrando] = useState(false);
  const [salida, setSalida] = useState(valorLocalPorDefecto);
  const [moviendo, setMoviendo] = useState(false);
  const moviendoRef = useRef(false);
  /* Cambios aplicados con la respuesta de la API: una carga pedida antes trae datos viejos. */
  const cambiosRef = useRef(0);
  const falloCargaRef = useRef('');

  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!ready) return;
    let cancelado = false;

    async function cargar() {
      const cambiosAlPedir = cambiosRef.current;
      try {
        const [viajes, dadores, camiones] = await Promise.all([
          listTrips(),
          listChargers(),
          puedeEditar ? listTrucks() : Promise.resolve([]),
        ]);
        if (cancelado) return;
        if (cambiosRef.current !== cambiosAlPedir) {
          setReloadKey((n) => n + 1);
          return;
        }
        setTrips(viajes);
        setChargers(dadores);
        setCamiones(camiones);
        /* Sólo se borra el error de una carga anterior: el de una acción se tiene que leer. */
        const previo = falloCargaRef.current;
        falloCargaRef.current = '';
        if (previo) setError((actual) => (actual === previo ? '' : actual));
        setCargaFallida(false);
      } catch (fallo) {
        if (cancelado) return;
        setCargaFallida(true);
        falloCargaRef.current =
          fallo instanceof ApiError ? fallo.message : 'No se pudieron cargar los viajes';
        setError(falloCargaRef.current);
      } finally {
        if (!cancelado) setCargando(false);
      }
    }

    void cargar();
    return () => {
      cancelado = true;
    };
  }, [ready, puedeEditar, reloadKey]);

  // Un camión ocupado no se oculta: se puede elegir y el destino se suma a su
  // viaje. La lista completa viene de /trucks; la ocupación, de los viajes.
  const ocupados = new Set(
    trips
      .filter(estaAbierto)
      .map((trip) => trip.truck_id)
      .filter((id): id is number => id !== null),
  );

  // El valor por defecto se deriva en render: escribirlo desde el efecto
  // dispara un render en cascada sin necesidad. Sólo se preselecciona un camión
  // libre: con todos ocupados se arranca en "Sin asignar", porque sumar una
  // parada al viaje de otro tiene que decidirlo alguien.
  const chargerSeleccionado = chargerId || String(chargers[0]?.id ?? '');
  const primerLibre = camiones.find((t) => !ocupados.has(t.id));
  const truckSeleccionado = truckId ?? String(primerLibre?.id ?? '');

  /* `trips` viene ordenado por salida: el primero abierto es el más reciente, como en el backend. */
  const viajeAbiertoDe = (id: number) =>
    trips.find((trip) => trip.truck_id === id && estaAbierto(trip));
  const viajeAbiertoDelCamion = truckSeleccionado
    ? viajeAbiertoDe(Number(truckSeleccionado))
    : undefined;
  /** Número que va a tener el destino si se suma a ese viaje. */
  const numeroDeParada =
    Math.max(0, ...(viajeAbiertoDelCamion?.stops.map((stop) => stop.seq) ?? [])) + 1;

  /* La respuesta de la API ya es el viaje actualizado: se usa sin esperar la recarga. */
  const guardarViaje = (viaje: Trip) => {
    cambiosRef.current += 1;
    setTrips((actuales) =>
      [viaje, ...actuales.filter((t) => t.id !== viaje.id)].sort(porSalida),
    );
    if (viaje.truck_id !== null) refrescarSeguimiento(viaje.truck_id);
  };

  /* Como `guardarViaje`, cuando la API devuelve sólo la parada: se reemplaza sobre lo
     último que se tenga del viaje, no sobre lo que había al hacer el pedido. */
  const guardarParada = (tripId: number, parada: TripStop) => {
    cambiosRef.current += 1;
    setTrips((actuales) =>
      actuales.map((t) =>
        t.id === tripId
          ? { ...t, stops: t.stops.map((s) => (s.id === parada.id ? parada : s)) }
          : t,
      ),
    );
    const truck = trips.find((t) => t.id === tripId)?.truck_id;
    if (truck !== undefined && truck !== null) refrescarSeguimiento(truck);
  };

  const agregarDador = async () => {
    if (guardandoDadorRef.current) return;
    const nombre = nuevoDador.trim();
    if (!nombre) return;
    guardandoDadorRef.current = true;
    setError('');
    try {
      const creado = await createCharger(nombre);
      cerrarDador();
      setChargerId(String(creado.id));
      setReloadKey((n) => n + 1);
    } catch (fallo) {
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo crear el dador de carga');
    } finally {
      guardandoDadorRef.current = false;
    }
  };

  /* Con un viaje abierto en el camión elegido, el destino se le suma; si no, se crea uno. */
  const enviar = async (event?: FormEvent): Promise<Envio | null> => {
    event?.preventDefault();
    if (enviandoRef.current) return null;
    enviandoRef.current = true;
    setError('');
    setAviso('');
    setEnviando(true);
    const abierto = viajeAbiertoDelCamion;
    const parada: TripStopPayload = elegido
      ? { address: destino, lat: elegido.lat, lng: elegido.lng }
      : { address: destino };
    try {
      let viaje: Trip;
      if (abierto) {
        viaje = await addTripStop(abierto.id, parada);
        const agregada = viaje.stops.reduce((ultima, s) => (s.seq > ultima.seq ? s : ultima));
        const chapa =
          camiones.find((t) => t.id === abierto.truck_id)?.plate ?? patente(abierto.truck_id);
        setAviso(
          `Parada ${agregada.seq} agregada al viaje de ${chapa}.${
            agregada.needs_review ? ` ${PENDIENTE_DE_UBICAR}` : ''
          }`,
        );
      } else {
        viaje = await createTrip({
          charger_id: Number(chargerSeleccionado),
          truck_id: truckSeleccionado ? Number(truckSeleccionado) : null,
          // `datetime-local` no lleva zona: el ISO la agrega en UTC y el backend
          // la exige, así que "07:30" no se interpreta como UTC por accidente.
          departure_at: new Date(salida).toISOString(),
          stops: [parada],
        });
        const pendiente = viaje.stops.some((stop) => stop.needs_review);
        setAviso(`Viaje #${viaje.id} creado.${pendiente ? ` ${PENDIENTE_DE_UBICAR}` : ''}`);
      }
      guardarViaje(viaje);
      // El camión queda elegido: el destino siguiente va a este mismo viaje.
      setTruckId(truckSeleccionado);
      setDestino('');
      setElegido(null);
      setReloadKey((n) => n + 1);
      return { viaje, agregada: abierto !== undefined };
    } catch (fallo) {
      const estado = fallo instanceof ApiError ? fallo.status : 0;
      // 404/409: lo que se veía quedó viejo (el viaje se cerró, o el camión ya tiene uno).
      if (estado === 404 || estado === 409) setReloadKey((n) => n + 1);
      if (!abierto && estado === 409) {
        setError(
          'Ese camión ya tiene un viaje abierto. Volvé a enviar el destino para sumarlo como parada.',
        );
      } else {
        setError(
          fallo instanceof ApiError
            ? fallo.message
            : abierto
              ? 'No se pudo agregar la parada'
              : 'No se pudo crear el viaje',
        );
      }
      return null;
    } finally {
      enviandoRef.current = false;
      setEnviando(false);
    }
  };

  /* Intercambia una parada pendiente con la pendiente vecina. */
  const moverParada = async (tripId: number, stopId: number, paso: -1 | 1) => {
    if (moviendoRef.current) return;
    const viaje = trips.find((t) => t.id === tripId);
    if (!viaje) return;
    const orden = viaje.stops
      .filter((stop) => stop.status === 'pending')
      .sort((a, b) => a.seq - b.seq)
      .map((stop) => stop.id);
    const desde = orden.indexOf(stopId);
    const hasta = desde + paso;
    if (desde < 0 || hasta < 0 || hasta >= orden.length) return;
    [orden[desde], orden[hasta]] = [orden[hasta], orden[desde]];

    moviendoRef.current = true;
    setMoviendo(true);
    setError('');
    setAviso('');
    try {
      guardarViaje(await reorderTripStops(tripId, orden));
    } catch (fallo) {
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo cambiar el orden');
      setReloadKey((n) => n + 1);
    } finally {
      moviendoRef.current = false;
      setMoviendo(false);
    }
  };

  const quitarParada = async (tripId: number, parada: TripStop) => {
    if (moviendoRef.current) return;
    moviendoRef.current = true;
    setMoviendo(true);
    setError('');
    setAviso('');
    try {
      const viaje = await removeTripStop(tripId, parada.id);
      guardarViaje(viaje);
      setAviso(
        `Parada ${parada.seq} quitada.${
          viaje.status === 'done' ? ' No quedan destinos por entregar: el viaje quedó finalizado.' : ''
        }`,
      );
    } catch (fallo) {
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo quitar la parada');
      setReloadKey((n) => n + 1);
    } finally {
      moviendoRef.current = false;
      setMoviendo(false);
    }
  };

  /*
   * Pin manual. Devuelve `null` cuando no queda nada que corregir en el formulario
   * (se guardó, o el viaje cambió y se recarga) y el mensaje si se puede reintentar.
   */
  const ubicarParada = async (
    tripId: number,
    parada: TripStop,
    punto: Punto,
  ): Promise<string | null> => {
    if (moviendoRef.current) return 'Se está guardando otro cambio. Probá de nuevo.';
    moviendoRef.current = true;
    setMoviendo(true);
    setError('');
    setAviso('');
    try {
      guardarParada(tripId, await pinTripStop(tripId, parada.id, punto));
      setAviso(`Parada ${parada.seq} ubicada.`);
      return null;
    } catch (fallo) {
      const mensaje = fallo instanceof ApiError ? fallo.message : 'No se pudo ubicar la parada';
      if (fallo instanceof ApiError && (fallo.status === 404 || fallo.status === 409)) {
        setError(mensaje);
        setReloadKey((n) => n + 1);
        return null;
      }
      return mensaje;
    } finally {
      moviendoRef.current = false;
      setMoviendo(false);
    }
  };

  const borrar = async (tripId: number): Promise<boolean> => {
    setError('');
    setAviso('');
    setBorrando(true);
    try {
      await deleteTrip(tripId);
      setABorrar(null);
      setAviso(`Viaje #${tripId} borrado.`);
      setReloadKey((n) => n + 1);
      return true;
    } catch (fallo) {
      setABorrar(null);
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo borrar el viaje');
      return false;
    } finally {
      setBorrando(false);
    }
  };

  const reiniciarAlta = useCallback((truckInicial = '') => {
    setChargerId('');
    setTruckId(truckInicial || null);
    setCreandoDador(false);
    setNuevoDador('');
    setDestino('');
    setElegido(null);
    setSalida(valorLocalPorDefecto());
    setError('');
    setAviso('');
  }, [
    setChargerId,
    setTruckId,
    setCreandoDador,
    setNuevoDador,
    setDestino,
    setElegido,
    setSalida,
    setError,
    setAviso,
  ]);

  const viajeABorrar = trips.find((t) => t.id === aBorrar);
  const viajeSel = trips.find((t) => t.id === viajeAbierto);
  /* La distancia y el tiempo a la próxima parada sólo existen si ese camión lleva este viaje. */
  const camionDelViaje =
    viajeSel && viajeSel.truck_id !== null && ['planned', 'in_progress'].includes(viajeSel.status)
      ? flota.find((t) => t.id === viajeSel.truck_id)
      : undefined;

  const nombreDador = (id: number) => chargers.find((c) => c.id === id)?.name ?? `#${id}`;
  const patente = (id: number | null) =>
    id === null ? '—' : (flota.find((t) => t.id === id)?.plate ?? `#${id}`);

  /* El recorrido hecho se mira en el mapa: acá sólo se pide y se navega. */
  const verRecorridoDelViaje = (truckId: number) => {
    verRecorrido(truckId);
    navigate('/map');
  };

  return {
    puedeEditar,
    ready,
    trips,
    chargers,
    camiones,
    error,
    setError,
    aviso,
    setAviso,
    cargando,
    cargaFallida,
    enviando,
    viajeAbierto,
    setViajeAbierto,
    viajeSel,
    camionDelViaje,
    creandoDador,
    abrirDador,
    cerrarDador,
    nuevoDador,
    setNuevoDador,
    chargerId,
    setChargerId,
    chargerSeleccionado,
    truckId,
    setTruckId,
    truckSeleccionado,
    viajeAbiertoDe,
    viajeAbiertoDelCamion,
    numeroDeParada,
    moverParada,
    quitarParada,
    ubicarParada,
    moviendo,
    ocupados,
    destino,
    setDestino,
    elegido,
    setElegido,
    aBorrar,
    setABorrar,
    borrando,
    viajeABorrar,
    salida,
    setSalida,
    agregarDador,
    enviar,
    borrar,
    nombreDador,
    patente,
    verRecorridoDelViaje,
    reiniciarAlta,
  };
}
