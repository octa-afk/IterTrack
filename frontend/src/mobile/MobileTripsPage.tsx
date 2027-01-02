import { useEffect, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { DateTimePicker } from '../components/DateTimePicker';
import { DestinationInput } from '../components/DestinationInput';
import { RowMenu } from '../components/RowMenu';
import { Select } from '../components/Select';
import { StateIcon } from '../components/StateIcon';
import { StopTimeline } from '../components/StopTimeline';
import { Toast } from '../components/Toast';
import { useDashboard } from '../state/useDashboard';
import {
  ESTADOS,
  HORA_LOCAL,
  ICONO_ESTADO,
  useTrips,
  valorLocalPorDefecto,
} from '../state/useTrips';
import { STATUS } from '../lib/trucks';
import type { Trip } from '../api/types';
import { Icon } from './icons';
import { Buscador, Cabecera, CabeceraDetalle, Fila, FilasEspera, Grupo, Pie } from './Piezas';
import { Segmentos } from './Segmentos';

const FILTROS = [
  { value: 'all', label: 'Todos' },
  { value: 'in_progress', label: 'En curso' },
  { value: 'planned', label: 'Planificados' },
  { value: 'done', label: 'Terminados' },
  { value: 'cancelled', label: 'Cancelados' },
] as const;

const HORA = (iso: string) =>
  new Date(iso).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hour12: false });

/** «Hoy», «Ayer», «Mañana» o la fecha, según la salida. */
function diaDeSalida(iso: string): string {
  const dia = new Date(iso);
  const hoy = new Date();
  const dias = Math.round(
    (new Date(dia.getFullYear(), dia.getMonth(), dia.getDate()).getTime() -
      new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate()).getTime()) /
      86_400_000,
  );
  if (dias === 0) return 'Hoy';
  if (dias === -1) return 'Ayer';
  if (dias === 1) return 'Mañana';
  const texto = dia.toLocaleDateString('es-AR', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: dia.getFullYear() === hoy.getFullYear() ? undefined : 'numeric',
  });
  return texto[0].toUpperCase() + texto.slice(1);
}

function avance(trip: Trip): string {
  const total = trip.stops.length;
  const destinos = `${total} ${total === 1 ? 'destino' : 'destinos'}`;
  if (trip.status !== 'in_progress') return destinos;
  return `${trip.stops.filter((s) => s.status === 'delivered').length} de ${destinos}`;
}

/*
 * Rutas en móvil: misma lógica que escritorio (`useTrips`), con detalle en
 * `/viajes?viaje=<id>` y alta en `/viajes?nuevo=1` (o `?camion=<id>`), el
 * mismo patrón de query que `/fleet?truck=<id>`.
 */
export default function MobileTripsPage() {
  const [params] = useSearchParams();
  const viajeParam = params.get('viaje');
  const viajeId =
    viajeParam !== null && viajeParam.trim() !== '' && Number.isFinite(Number(viajeParam))
      ? Number(viajeParam)
      : null;
  const camionParam = params.get('camion');
  const nuevoParam = params.get('nuevo');
  const altaAbierta = nuevoParam === '1' || camionParam !== null;

  const viajes = useTrips();
  const { ready } = viajes;

  useEffect(() => {
    if (!ready || !viajes.puedeEditar || !altaAbierta) return;
    viajes.reiniciarAlta(camionParam ?? '');
    // Sólo al abrir el alta o cambiar de query de alta; no debe resetear al tipear.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, viajes.puedeEditar, altaAbierta, camionParam, nuevoParam, viajes.reiniciarAlta]);

  if (!ready) {
    return (
      <section className="m-screen m-rutas">
        <Cabecera titulo={viajeId !== null ? 'Viaje' : 'Rutas'} />
        <FilasEspera />
      </section>
    );
  }

  if (viajeId !== null) {
    return <DetalleViaje id={viajeId} viajes={viajes} />;
  }
  if (altaAbierta && viajes.puedeEditar) {
    return <AltaViaje viajes={viajes} />;
  }
  return <ListaViajes viajes={viajes} />;
}

type TripsState = ReturnType<typeof useTrips>;

function ListaViajes({ viajes }: { viajes: TripsState }) {
  const {
    trips,
    cargando,
    cargaFallida,
    error,
    setError,
    aviso,
    setAviso,
    puedeEditar,
    nombreDador,
    patente,
  } = viajes;
  const navigate = useNavigate();
  const [busqueda, setBusqueda] = useState('');
  const [estado, setEstado] = useState<(typeof FILTROS)[number]['value']>('all');

  const texto = busqueda.trim().toLowerCase();
  const visibles = trips.filter(
    (trip) =>
      (estado === 'all' || trip.status === estado) &&
      (!texto ||
        `${nombreDador(trip.charger_id)} ${patente(trip.truck_id)}`.toLowerCase().includes(texto)),
  );
  const dias = new Map<string, Trip[]>();
  for (const trip of visibles) {
    const dia = diaDeSalida(trip.departure_at);
    dias.set(dia, [...(dias.get(dia) ?? []), trip]);
  }

  return (
    <section className="m-screen m-rutas">
      <Cabecera
        titulo="Rutas"
        cuenta={
          cargando
            ? undefined
            : visibles.length === trips.length
              ? `${trips.length} ${trips.length === 1 ? 'viaje' : 'viajes'}`
              : `${visibles.length} de ${trips.length}`
        }
      />

      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <Buscador valor={busqueda} onCambiar={setBusqueda} texto="Dador o patente" />
      <Segmentos label="Filtrar por estado" activa={estado}>
        {FILTROS.map((f) => (
          <button
            key={f.value}
            className="m-chip"
            type="button"
            aria-pressed={estado === f.value}
            onClick={() => setEstado(f.value)}
          >
            {f.label}
          </button>
        ))}
      </Segmentos>

      {cargando && <FilasEspera />}
      {!cargando && !visibles.length && (
        <p className="m-empty">
          {cargaFallida
            ? 'No se pudieron cargar los viajes.'
            : trips.length
              ? 'Ningún viaje coincide con los filtros.'
              : 'Todavía no hay viajes cargados.'}
        </p>
      )}

      {[...dias].map(([dia, lista]) => (
        <Grupo key={dia} titulo={dia}>
          {lista.map((trip) => {
            const sinUbicar = trip.stops.filter((s) => s.needs_review).length;
            return (
              <Fila
                key={trip.id}
                icono={
                  <StateIcon
                    kind={ICONO_ESTADO[trip.status] ?? 'stop'}
                    title={ESTADOS[trip.status] ?? trip.status}
                  />
                }
                titulo={nombreDador(trip.charger_id)}
                sub={[
                  patente(trip.truck_id),
                  avance(trip),
                  sinUbicar > 0 && `${sinUbicar} sin ubicar`,
                ]
                  .filter(Boolean)
                  .join(' · ')}
                valor={<span className="m-fila__hora">{HORA(trip.departure_at)}</span>}
                onClick={() => navigate(`/viajes?viaje=${trip.id}`)}
              />
            );
          })}
        </Grupo>
      ))}

      {!cargando && !puedeEditar && (
        <div className="m-notice">
          <span className="m-notice__icon">
            <Icon name="lock" size={20} />
          </span>
          <div>
            <h2>Nuevo viaje</h2>
            <p>
              Tu cuenta es de solo lectura. Para crear viajes necesitás una cuenta administradora de
              la organización.
            </p>
          </div>
        </div>
      )}

      {puedeEditar && (
        <Pie>
          <button
            className="m-pie__btn"
            type="button"
            onClick={() => navigate('/viajes?nuevo=1')}
          >
            Nuevo viaje
          </button>
        </Pie>
      )}
    </section>
  );
}

function DetalleViaje({ id, viajes }: { id: number; viajes: TripsState }) {
  const {
    trips,
    cargando,
    error,
    setError,
    aviso,
    setAviso,
    puedeEditar,
    setABorrar,
    borrando,
    viajeABorrar,
    borrar,
    nombreDador,
    patente,
    verRecorridoDelViaje,
    viajeAbiertoDe,
    moverParada,
    quitarParada,
    ubicarParada,
    moviendo,
  } = viajes;
  const { trucks: flota } = useDashboard();
  const navigate = useNavigate();

  const viaje = trips.find((t) => t.id === id);
  const estado = viaje ? (ESTADOS[viaje.status] ?? viaje.status) : '';
  const icono = viaje ? (ICONO_ESTADO[viaje.status] ?? 'stop') : 'stop';
  const enFlota = viaje && flota.find((t) => t.id === viaje.truck_id);
  const camionDelViaje =
    viaje &&
    viaje.truck_id !== null &&
    ['planned', 'in_progress'].includes(viaje.status)
      ? flota.find((t) => t.id === viaje.truck_id)
      : undefined;

  const abierto = !!viaje && (viaje.status === 'planned' || viaje.status === 'in_progress');
  /* Sólo el viaje que recibiría la parada: el abierto más reciente de su camión. */
  const puedeSumarParada =
    puedeEditar && !!viaje && viaje.truck_id !== null && viajeAbiertoDe(viaje.truck_id)?.id === viaje.id;

  const confirmarBorrado = async () => {
    if (!viajeABorrar) return;
    const ok = await borrar(viajeABorrar.id);
    if (ok) navigate('/viajes');
  };

  return (
    <section className="m-screen m-rutas">
      <CabeceraDetalle
        titulo={viaje ? nombreDador(viaje.charger_id) : cargando ? 'Cargando…' : 'No encontrado'}
        sub={
          viaje && (
            <>
              <StateIcon kind={icono} />
              {estado} · {HORA_LOCAL(viaje.departure_at)}
            </>
          )
        }
        volver={() => navigate('/viajes')}
        etiquetaVolver="Volver a rutas"
        acciones={
          viaje &&
          puedeEditar && (
            <RowMenu
              etiqueta="Más opciones del viaje"
              opciones={[
                { etiqueta: 'Borrar ruta', peligro: true, onElegir: () => setABorrar(viaje.id) },
              ]}
            />
          )
        }
      />

      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      {viaje ? (
        <>
          {viaje.truck_id !== null && (
            <Grupo>
              <Fila
                icono={<Icon name="truck" size={20} />}
                titulo={patente(viaje.truck_id)}
                sub={
                  enFlota
                    ? enFlota.active && enFlota.status !== 'stop'
                      ? `${STATUS[enFlota.status].label} · ${enFlota.speed} km/h`
                      : STATUS.stop.label
                    : 'Camión del viaje'
                }
                onClick={() =>
                  navigate(`/fleet?truck=${viaje.truck_id}`, { state: { desdeViaje: true } })
                }
              />
            </Grupo>
          )}

          <Grupo>
            <div className="m-paradas">
              {viaje.stops.length ? (
                <StopTimeline
                  key={viaje.id}
                  stops={viaje.stops}
                  truck={camionDelViaje ?? null}
                  movil
                  onMover={
                    puedeEditar && abierto
                      ? (stopId, paso) => void moverParada(viaje.id, stopId, paso)
                      : undefined
                  }
                  onQuitar={
                    puedeEditar && abierto ? (stop) => quitarParada(viaje.id, stop) : undefined
                  }
                  onUbicar={
                    puedeEditar && abierto
                      ? (stop, punto) => ubicarParada(viaje.id, stop, punto)
                      : undefined
                  }
                  moviendo={moviendo}
                />
              ) : (
                <p className="m-empty">Este viaje todavía no tiene destinos.</p>
              )}
            </div>
          </Grupo>

          {(puedeSumarParada || viaje.truck_id !== null) && (
            <Pie>
              {puedeSumarParada && (
                <button
                  className="m-pie__sec"
                  type="button"
                  onClick={() =>
                    navigate(`/viajes?camion=${viaje.truck_id}`, { state: { desdeViaje: viaje.id } })
                  }
                >
                  Agregar parada
                </button>
              )}
              {viaje.truck_id !== null && (
                <button
                  className="m-pie__btn"
                  type="button"
                  onClick={() => verRecorridoDelViaje(viaje.truck_id as number)}
                >
                  Ver recorrido
                </button>
              )}
            </Pie>
          )}
        </>
      ) : (
        <p className="m-empty">
          {cargando
            ? 'Cargando el viaje…'
            : viajes.cargaFallida
              ? 'No se pudieron cargar los viajes.'
              : 'Ese viaje no está en tu lista.'}
        </p>
      )}

      <ConfirmDialog
        abierto={viajeABorrar !== undefined}
        titulo="¿Borrar esta ruta?"
        accion="Borrar ruta"
        ocupado={borrando}
        onCancelar={() => setABorrar(null)}
        onConfirmar={() => void confirmarBorrado()}
      >
        {viajeABorrar && (
          <>
            Se eliminan el viaje de <b>{nombreDador(viajeABorrar.charger_id)}</b> (camión{' '}
            <b>{patente(viajeABorrar.truck_id)}</b>, {HORA_LOCAL(viajeABorrar.departure_at)}) y{' '}
            {viajeABorrar.stops.length === 1
              ? 'su destino'
              : `sus ${viajeABorrar.stops.length} destinos`}.
            No se puede deshacer.
          </>
        )}
      </ConfirmDialog>
    </section>
  );
}

function AltaViaje({ viajes }: { viajes: TripsState }) {
  const {
    chargers,
    camiones,
    ocupados,
    chargerSeleccionado,
    setChargerId,
    creandoDador,
    abrirDador,
    cerrarDador,
    nuevoDador,
    setNuevoDador,
    agregarDador,
    truckSeleccionado,
    setTruckId,
    viajeAbiertoDelCamion,
    numeroDeParada,
    nombreDador,
    cargando,
    destino,
    setDestino,
    setElegido,
    salida,
    setSalida,
    enviando,
    error,
    setError,
    aviso,
    setAviso,
    enviar,
  } = viajes;
  const navigate = useNavigate();
  /* Viaje desde cuyo detalle se tocó «Agregar parada»: «Atrás» y el alta vuelven ahí. */
  const desdeViaje = (useLocation().state as { desdeViaje?: number } | null)?.desdeViaje;

  const alEnviar = async (event: React.FormEvent) => {
    const envio = await enviar(event);
    if (!envio) return;
    if (!envio.agregada) navigate('/viajes');
    else if (envio.viaje.id === desdeViaje) navigate(-1);
    else navigate(`/viajes?viaje=${envio.viaje.id}`, { replace: true });
  };

  return (
    <section className="m-screen m-rutas">
      <CabeceraDetalle
        titulo={viajeAbiertoDelCamion ? 'Agregar parada' : 'Nuevo viaje'}
        volver={() => (desdeViaje === undefined ? navigate('/viajes') : navigate(-1))}
        etiquetaVolver={desdeViaje === undefined ? 'Volver a rutas' : 'Volver al viaje'}
      />

      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <form id="alta-viaje" className="m-card m-rutas-form" onSubmit={(e) => void alEnviar(e)}>
        {!viajeAbiertoDelCamion && (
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
                  buscar
                  opciones={chargers.map((c) => ({ value: String(c.id), label: c.name }))}
                />
              )}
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
                    aria-label={
                      creandoDador
                        ? 'Cancelar alta de dador de carga'
                        : 'Agregar dador de carga'
                    }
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
        )}

        <div className="field">
          <span>Camión</span>
          <Select
            value={truckSeleccionado}
            onChange={setTruckId}
            label="Camión"
            buscar
            opciones={[
              { value: '', label: 'Sin asignar' },
              ...camiones.map((t) => ({
                value: String(t.id),
                label: `${t.plate}${ocupados.has(t.id) ? ' · con viaje abierto' : ''}`,
              })),
            ]}
          />
          {viajeAbiertoDelCamion && (
            <p className="hint">
              Viaje de {nombreDador(viajeAbiertoDelCamion.charger_id)}, salida{' '}
              {HORA_LOCAL(viajeAbiertoDelCamion.departure_at)}: el destino se agrega al final como
              parada {numeroDeParada}.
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

        {!viajeAbiertoDelCamion && (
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
        )}

        <p className="hint">
          {viajeAbiertoDelCamion
            ? 'Si la dirección no se puede ubicar, la parada se agrega igual y queda pendiente de revisión. Desde el detalle del viaje se ubica, se quita o se cambia el orden.'
            : 'Si la dirección no se puede ubicar, el viaje se crea igual y el destino queda pendiente de revisión: se ubica desde el detalle del viaje.'}
        </p>
      </form>

      <Pie>
        <button
          className="m-pie__btn"
          type="submit"
          form="alta-viaje"
          disabled={enviando || cargando || (!viajeAbiertoDelCamion && !chargers.length)}
        >
          {viajeAbiertoDelCamion
            ? enviando
              ? 'Agregando…'
              : 'Agregar parada'
            : enviando
              ? 'Creando…'
              : 'Crear viaje'}
        </button>
      </Pie>
    </section>
  );
}
