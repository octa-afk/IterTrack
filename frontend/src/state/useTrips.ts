import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import {
  createCharger,
  createTrip,
  deleteTrip,
  listChargers,
  listTrips,
} from '../api/destinations';
import { listTrucks } from '../api/trucks';
import type { Charger, Trip } from '../api/types';
import type { StateKind } from '../components/StateIcon';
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

export function valorLocalPorDefecto(): string {
  const ahora = new Date();
  ahora.setMinutes(0, 0, 0);
  ahora.setHours(ahora.getHours() + 1);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${ahora.getFullYear()}-${pad(ahora.getMonth() + 1)}-${pad(ahora.getDate())}T${pad(
    ahora.getHours(),
  )}:${pad(ahora.getMinutes())}`;
}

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
  // `?camion=<id>` llega desde el detalle de un camión sin viaje: queda elegido.
  const [truckId, setTruckId] = useState(() => params.get('camion') ?? '');
  const [destino, setDestino] = useState('');
  // Sugerencia elegida del listado: viaja con su coordenada ya resuelta.
  const [elegido, setElegido] = useState<{ lat: number; lng: number } | null>(null);
  // Viaje que espera la confirmación de borrado (ventana propia, no la del navegador).
  const [aBorrar, setABorrar] = useState<number | null>(null);
  const [borrando, setBorrando] = useState(false);
  const [salida, setSalida] = useState(valorLocalPorDefecto);

  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!ready) return;
    let cancelado = false;

    async function cargar() {
      try {
        const [viajes, dadores, camiones] = await Promise.all([
          listTrips(),
          listChargers(),
          puedeEditar ? listTrucks() : Promise.resolve([]),
        ]);
        if (cancelado) return;
        setTrips(viajes);
        setChargers(dadores);
        setCamiones(camiones);
        setError('');
        setCargaFallida(false);
      } catch (fallo) {
        if (cancelado) return;
        setCargaFallida(true);
        setError(
          fallo instanceof ApiError ? fallo.message : 'No se pudieron cargar los viajes',
        );
      } finally {
        if (!cancelado) setCargando(false);
      }
    }

    void cargar();
    return () => {
      cancelado = true;
    };
  }, [ready, puedeEditar, reloadKey]);

  // Un camión ocupado no se oculta: se puede elegir y el viaje anterior se
  // cancela. La lista completa viene de /trucks; la ocupación, de los viajes.
  const ocupados = new Set(
    trips
      .filter((trip) => trip.status === 'planned' || trip.status === 'in_progress')
      .map((trip) => trip.truck_id)
      .filter((id): id is number => id !== null),
  );

  // El valor por defecto se deriva en render: escribirlo desde el efecto
  // dispara un render en cascada sin necesidad. Sólo se preselecciona un camión
  // libre: con todos ocupados se arranca en "Sin asignar", porque elegir uno
  // cancela su viaje y eso no puede pasar sin que alguien lo decida.
  const chargerSeleccionado = chargerId || String(chargers[0]?.id ?? '');
  const primerLibre = camiones.find((t) => !ocupados.has(t.id));
  const truckSeleccionado = truckId || String(primerLibre?.id ?? '');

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

  const camionOcupado = truckSeleccionado !== '' && ocupados.has(Number(truckSeleccionado));

  const enviar = async (event?: FormEvent): Promise<boolean> => {
    event?.preventDefault();
    if (enviandoRef.current) return false;
    enviandoRef.current = true;
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      const viaje = await createTrip({
        charger_id: Number(chargerSeleccionado),
        truck_id: truckSeleccionado ? Number(truckSeleccionado) : null,
        replace_open_trip: camionOcupado,
        // `datetime-local` no lleva zona: el ISO la agrega en UTC y el backend
        // la exige, así que "07:30" no se interpreta como UTC por accidente.
        departure_at: new Date(salida).toISOString(),
        stops: [elegido ? { address: destino, lat: elegido.lat, lng: elegido.lng } : { address: destino }],
      });
      const pendiente = viaje.stops.some((stop) => stop.needs_review);
      setAviso(
        pendiente
          ? `Viaje #${viaje.id} creado. El destino quedó pendiente de ubicar: resolvelo desde el pin en el mapa.`
          : `Viaje #${viaje.id} creado.`,
      );
      setDestino('');
      setElegido(null);
      setReloadKey((n) => n + 1);
      return true;
    } catch (fallo) {
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo crear el viaje');
      return false;
    } finally {
      enviandoRef.current = false;
      setEnviando(false);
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
    setTruckId(truckInicial);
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
    camionOcupado,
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
