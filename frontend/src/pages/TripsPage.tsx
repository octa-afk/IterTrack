import { useEffect, useState } from 'react';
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
import { ConfirmDialog } from '../components/ConfirmDialog';
import { DateTimePicker } from '../components/DateTimePicker';
import { DestinationInput } from '../components/DestinationInput';
import { RowMenu } from '../components/RowMenu';
import { Select } from '../components/Select';
import { Toast } from '../components/Toast';
import { StateIcon, type StateKind } from '../components/StateIcon';
import { StopTimeline } from '../components/StopTimeline';
import { useDashboard } from '../state/useDashboard';

/*
 * Rutas: viajes con destinos. El formulario sólo existe para `org_admin`
 * porque crear un viaje es escritura; `member` ve la lista y nada más.
 */
const ESTADOS: Record<string, string> = {
  planned: 'Planificado',
  in_progress: 'En curso',
  done: 'Finalizado',
  cancelled: 'Cancelado',
};

const HORA_LOCAL = (iso: string) =>
  new Date(iso).toLocaleString('es-AR', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });

const ICONO_ESTADO: Record<string, StateKind> = {
  planned: 'planned',
  in_progress: 'move',
  done: 'done',
  cancelled: 'cancelled',
};

function valorLocalPorDefecto(): string {
  const ahora = new Date();
  ahora.setMinutes(0, 0, 0);
  ahora.setHours(ahora.getHours() + 1);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${ahora.getFullYear()}-${pad(ahora.getMonth() + 1)}-${pad(ahora.getDate())}T${pad(
    ahora.getHours(),
  )}:${pad(ahora.getMinutes())}`;
}

export default function TripsPage() {
  const { role, trucks: flota, verRecorrido } = useDashboard();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const puedeEditar = role === 'org_admin' || role === 'platform_admin';

  const [trips, setTrips] = useState<Trip[]>([]);
  const [chargers, setChargers] = useState<Charger[]>([]);
  const [camiones, setCamiones] = useState<{ id: number; plate: string }[]>([]);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [enviando, setEnviando] = useState(false);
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
      } catch (fallo) {
        if (cancelado) return;
        setError(
          fallo instanceof ApiError ? fallo.message : 'No se pudieron cargar los viajes',
        );
      }
    }

    void cargar();
    return () => {
      cancelado = true;
    };
  }, [puedeEditar, reloadKey]);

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
    const nombre = nuevoDador.trim();
    if (!nombre) return;
    setError('');
    try {
      const creado = await createCharger(nombre);
      cerrarDador();
      setChargerId(String(creado.id));
      setReloadKey((n) => n + 1);
    } catch (fallo) {
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo crear el dador de carga');
    }
  };

  const camionOcupado = truckSeleccionado !== '' && ocupados.has(Number(truckSeleccionado));

  const enviar = async (event: React.FormEvent) => {
    event.preventDefault();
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
    } catch (fallo) {
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo crear el viaje');
    } finally {
      setEnviando(false);
    }
  };

  const borrar = async (tripId: number) => {
    setError('');
    setAviso('');
    setBorrando(true);
    try {
      await deleteTrip(tripId);
      setABorrar(null);
      setAviso(`Viaje #${tripId} borrado.`);
      setReloadKey((n) => n + 1);
    } catch (fallo) {
      setABorrar(null);
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo borrar el viaje');
    } finally {
      setBorrando(false);
    }
  };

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

  return (
    <div className={puedeEditar || viajeSel ? 'section-page' : 'section-page solo'}>
      <div className="card trips-card">
        <div className="card-h">
          <h3>Viajes</h3>
          <span className="tag">{trips.length}</span>
        </div>

        <ConfirmDialog
          abierto={viajeABorrar !== undefined}
          titulo="¿Borrar esta ruta?"
          accion="Borrar ruta"
          ocupado={borrando}
          onCancelar={() => setABorrar(null)}
          onConfirmar={() => viajeABorrar && void borrar(viajeABorrar.id)}
        >
          {viajeABorrar && (
            <>
              Se eliminan el viaje de <b>{nombreDador(viajeABorrar.charger_id)}</b> (camión{' '}
              <b>{patente(viajeABorrar.truck_id)}</b>, {HORA_LOCAL(viajeABorrar.departure_at)}) y{' '}
              {viajeABorrar.stops.length === 1 ? 'su destino' : `sus ${viajeABorrar.stops.length} destinos`}.
              No se puede deshacer.
            </>
          )}
        </ConfirmDialog>
        <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
        <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

        <div className="trips-wrap">
          <table className="trips-table">
            <thead>
              <tr>
                <th>Salida</th>
                <th>Dador de carga</th>
                <th>Camión</th>
                <th>Destinos</th>
                <th className="trip-actions-h" aria-label="Más opciones"></th>
              </tr>
            </thead>
            <tbody>
              {!trips.length && (
                <tr>
                  <td className="empty" colSpan={5}>
                    {puedeEditar
                      ? 'Todavía no hay viajes. Creá el primero desde el formulario.'
                      : 'Todavía no hay viajes cargados.'}
                  </td>
                </tr>
              )}
              {trips.map((trip) => {
                const pendientes = trip.stops.filter((s) => s.needs_review).length;
                const truckId = trip.truck_id;
                return (
                  <tr
                    key={trip.id}
                    className={trip.id === viajeAbierto ? 'sel' : undefined}
                    tabIndex={0}
                    aria-selected={trip.id === viajeAbierto}
                    onClick={() => setViajeAbierto(trip.id === viajeAbierto ? null : trip.id)}
                    onKeyDown={(e) => {
                      if (e.target !== e.currentTarget) return;
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setViajeAbierto(trip.id === viajeAbierto ? null : trip.id);
                      }
                    }}
                  >
                    <td>{HORA_LOCAL(trip.departure_at)}</td>
                    <td className="plate" title={nombreDador(trip.charger_id)}>
                      <span className="estado">
                        <StateIcon
                          kind={ICONO_ESTADO[trip.status] ?? 'stop'}
                          title={ESTADOS[trip.status] ?? trip.status}
                        />
                        {nombreDador(trip.charger_id)}
                      </span>
                    </td>
                    <td>{patente(truckId)}</td>
                    <td>
                      {trip.stops.length}
                      {pendientes > 0 && (
                        <span className="badge-off">{pendientes} sin ubicar</span>
                      )}
                    </td>
                    <td className="trip-actions" onClick={(e) => e.stopPropagation()}>
                        <RowMenu
                          etiqueta={`Más opciones del viaje ${trip.id}`}
                          opciones={[
                            ...(truckId !== null
                              ? [
                                  {
                                    etiqueta: 'Ver recorrido',
                                    onElegir: () => verRecorridoDelViaje(truckId),
                                  },
                                ]
                              : []),
                            ...(puedeEditar
                              ? [
                                  {
                                    etiqueta: 'Borrar ruta',
                                    peligro: true,
                                    onElegir: () => setABorrar(trip.id),
                                  },
                                ]
                              : []),
                          ]}
                        />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {viajeSel && (
        <aside className="card trip-detail" aria-label="Recorrido del viaje">
          <header className="trip-detail-h">
            <div>
              <span className="trip-detail-cap">Recorrido</span>
              <h3>{nombreDador(viajeSel.charger_id)}</h3>
              <span className="trip-detail-sub">
                {viajeSel.truck_id !== null ? `Camión ${patente(viajeSel.truck_id)} · ` : ''}
                salida {HORA_LOCAL(viajeSel.departure_at)} · {ESTADOS[viajeSel.status] ?? viajeSel.status}
              </span>
            </div>
            <button
              type="button"
              className="trip-detail-x"
              aria-label="Cerrar el recorrido"
              title="Cerrar"
              onClick={() => setViajeAbierto(null)}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          </header>
          <div className="trip-detail-body">
            {viajeSel.stops.length ? (
              <StopTimeline key={viajeSel.id} stops={viajeSel.stops} truck={camionDelViaje ?? null} />
            ) : (
              <p className="noSel">Este viaje todavía no tiene destinos.</p>
            )}
          </div>
        </aside>
      )}

      {!viajeSel && !puedeEditar && (
        <div className="card form-card">
          <div className="card-h">
            <h3>Nuevo viaje</h3>
          </div>
          <p className="noSel">
            Tu cuenta es de solo lectura. Para crear viajes necesitás una cuenta
            administradora de la organización.
          </p>
        </div>
      )}

      {!viajeSel && puedeEditar && (
        <div className="card form-card">
          <div className="card-h">
            <h3>Nuevo viaje</h3>
          </div>
          <form className="trip-form" onSubmit={enviar}>
            <div className="field">
              <span>Dador de carga</span>
              <div className="inline-add">
                {creandoDador || !chargers.length ? (
                  <input
                    value={nuevoDador}
                    onChange={(e) => setNuevoDador(e.target.value)}
                    placeholder="Colchones Sur"
                    aria-label="Nombre del dador de carga"
                    required
                    minLength={2}
                    autoFocus={creandoDador}
                  />
                ) : (
                  <Select
                    value={chargerSeleccionado}
                    onChange={setChargerId}
                    label="Dador de carga"
                    opciones={chargers.map((c) => ({ value: String(c.id), label: c.name }))}
                  />
                )}
                {/* La tilde vive siempre bajo la «+/×» y sale de ahí al abrir el alta. */}
                <div
                  className="dador-acc"
                  data-abierto={creandoDador || !chargers.length ? '' : undefined}
                  data-solo={!chargers.length ? '' : undefined}
                >
                  <button
                    type="button"
                    className="btn-secondary btn-mas btn-ok"
                    onClick={agregarDador}
                    disabled={nuevoDador.trim().length < 2}
                    title="Guardar dador de carga"
                    aria-label="Guardar dador de carga"
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M5 12.5l4.5 4.5L19 7.5" />
                    </svg>
                  </button>
                  {chargers.length > 0 && (
                    <button
                      type="button"
                      className={creandoDador ? 'btn-secondary btn-mas is-x' : 'btn-secondary btn-mas'}
                      title={creandoDador ? 'Cancelar' : 'Agregar dador de carga'}
                      aria-label={creandoDador ? 'Cancelar alta de dador de carga' : 'Agregar dador de carga'}
                      onClick={() => (creandoDador ? cerrarDador() : abrirDador())}
                    >
                      <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M12 5v14M5 12h14" />
                      </svg>
                    </button>
                  )}
                </div>
              </div>
            </div>

            <div className="field">
              <span>Camión del depósito</span>
              <Select
                value={truckSeleccionado}
                onChange={setTruckId}
                label="Camión del depósito"
                opciones={[
                  { value: '', label: 'Sin asignar' },
                  ...camiones.map((t) => ({
                    value: String(t.id),
                    label: `${t.plate}${ocupados.has(t.id) ? ' · con viaje abierto' : ''}`,
                  })),
                ]}
              />
              {camionOcupado && (
                <p className="hint">
                  {camiones.find((t) => String(t.id) === truckSeleccionado)?.plate} tiene un
                  viaje abierto: al crear este, el anterior queda cancelado.
                </p>
              )}
            </div>

            <div className="field">
              <span>Destino</span>
              <DestinationInput
                value={destino}
                onChange={setDestino}
                onPick={(sugerencia) => setElegido(sugerencia)}
              />
            </div>

            <div className="field">
              <span>Salida</span>
              <DateTimePicker
                value={salida}
                onChange={setSalida}
                min={valorLocalPorDefecto().slice(0, 10) + 'T00:00'}
                label="Hora de salida"
                required
              />
            </div>

            <button className="btn-primary" type="submit" disabled={enviando || !chargers.length}>
              {enviando ? 'Creando…' : 'Crear viaje'}
            </button>
            <p className="hint">
              Si la dirección no se puede ubicar, el viaje se crea igual y el destino queda
              pendiente de revisión.
            </p>
          </form>
        </div>
      )}
    </div>
  );
}
