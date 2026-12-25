import { useEffect } from 'react';
import { useLocation, useNavigate, useOutletContext, useSearchParams } from 'react-router-dom';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { DateTimePicker } from '../components/DateTimePicker';
import { DestinationInput } from '../components/DestinationInput';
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
import type { MobileOutletContext } from './context';
import { Icon } from './icons';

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
  const { openDrawer } = useOutletContext<MobileOutletContext>();

  useEffect(() => {
    if (!ready || !viajes.puedeEditar || !altaAbierta) return;
    viajes.reiniciarAlta(camionParam ?? '');
    // Sólo al abrir el alta o cambiar de query de alta; no debe resetear al tipear.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, viajes.puedeEditar, altaAbierta, camionParam, nuevoParam, viajes.reiniciarAlta]);

  if (!ready) {
    return (
      <section className="m-screen m-rutas">
        <header className="m-appbar">
          <button
            className="m-btn-round"
            type="button"
            onClick={openDrawer}
            aria-label="Abrir menú"
          >
            <Icon name="menu" />
          </button>
          <h1>{viajeId !== null ? 'Viaje' : 'Rutas'}</h1>
        </header>
        <p className="m-empty" role="status">
          Cargando…
        </p>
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
  const { openDrawer } = useOutletContext<MobileOutletContext>();
  const navigate = useNavigate();

  return (
    <section className="m-screen m-rutas">
      <header className="m-appbar">
        <button
          className="m-btn-round"
          type="button"
          onClick={openDrawer}
          aria-label="Abrir menú"
        >
          <Icon name="menu" />
        </button>
        <h1>Rutas</h1>
        <span className="m-count">{trips.length}</span>
        {puedeEditar && (
          <button
            className="m-btn-round"
            type="button"
            onClick={() => navigate('/viajes?nuevo=1')}
            aria-label="Nuevo viaje"
          >
            <Icon name="plus" />
          </button>
        )}
      </header>

      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <div className="m-list">
        {cargando && (
          <p className="m-empty" role="status">
            Cargando viajes…
          </p>
        )}

        {!cargando && !trips.length && (
          <p className="m-empty">
            {cargaFallida ? 'No se pudieron cargar los viajes.' : 'Todavía no hay viajes cargados.'}
          </p>
        )}

        {trips.map((trip) => {
          const estado = ESTADOS[trip.status] ?? trip.status;
          const icono = ICONO_ESTADO[trip.status] ?? 'stop';
          return (
            <button
              className="m-card"
              type="button"
              key={trip.id}
              onClick={() => navigate(`/viajes?viaje=${trip.id}`)}
            >
              <div className="m-card__head">
                <StateIcon kind={icono} title={estado} />
                <span className="m-card__title">{nombreDador(trip.charger_id)}</span>
                <span className="m-card__meta">{HORA_LOCAL(trip.departure_at)}</span>
                <Icon name="chevronRight" size={18} />
              </div>
              <div className="m-card__grid">
                <div>
                  <div className="m-label">Camión</div>
                  <div className="m-value">{patente(trip.truck_id)}</div>
                </div>
                <div>
                  <div className="m-label">Destinos</div>
                  <div className="m-value">{trip.stops.length}</div>
                </div>
                <div className="m-card__heading">
                  <div className="m-label">Estado</div>
                  <div className="m-value">{estado}</div>
                </div>
              </div>
            </button>
          );
        })}

        {!cargando && !puedeEditar && (
          <div className="m-notice">
            <span className="m-notice__icon">
              <Icon name="lock" size={20} />
            </span>
            <div>
              <h2>Nuevo viaje</h2>
              <p>
                Tu cuenta es de solo lectura. Para crear viajes necesitás una
                cuenta administradora de la organización.
              </p>
            </div>
          </div>
        )}
      </div>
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
      <header className="m-appbar">
        <button
          className="m-btn-round"
          type="button"
          onClick={() => navigate('/viajes')}
          aria-label="Volver a rutas"
        >
          <Icon name="back" />
        </button>
        <div className="m-appbar__text">
          <h1>
            {viaje
              ? nombreDador(viaje.charger_id)
              : cargando
                ? 'Cargando…'
                : 'No encontrado'}
          </h1>
          {viaje && (
            <div className="m-appbar__sub">
              <StateIcon kind={icono} />
              {estado} · {HORA_LOCAL(viaje.departure_at)}
            </div>
          )}
        </div>
      </header>

      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      {viaje ? (
        <>
          <div className="m-list">
            <div className="m-card">
              <div className="m-card__grid m-rutas-meta">
                <div>
                  <div className="m-label">Camión</div>
                  <div className="m-value">{patente(viaje.truck_id)}</div>
                </div>
                <div>
                  <div className="m-label">Destinos</div>
                  <div className="m-value">{viaje.stops.length}</div>
                </div>
              </div>
            </div>

            <div className="m-card m-rutas-stops">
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

            {puedeSumarParada && (
              <button
                className="m-btn-soft"
                type="button"
                onClick={() =>
                  navigate(`/viajes?camion=${viaje.truck_id}`, { state: { desdeViaje: viaje.id } })
                }
              >
                <Icon name="plus" size={18} />
                Agregar parada
              </button>
            )}

            {viaje.truck_id !== null && (
              <button
                className="m-btn-dark"
                type="button"
                onClick={() => verRecorridoDelViaje(viaje.truck_id as number)}
              >
                <Icon name="route" size={20} />
                Ver recorrido
              </button>
            )}

            {puedeEditar && (
              <button
                className="m-btn-soft m-rutas-danger"
                type="button"
                onClick={() => setABorrar(viaje.id)}
              >
                <Icon name="close" size={18} />
                Borrar ruta
              </button>
            )}
          </div>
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
      <header className="m-appbar">
        <button
          className="m-btn-round"
          type="button"
          onClick={() => (desdeViaje === undefined ? navigate('/viajes') : navigate(-1))}
          aria-label={desdeViaje === undefined ? 'Volver a rutas' : 'Volver al viaje'}
        >
          <Icon name="back" />
        </button>
        <h1>{viajeAbiertoDelCamion ? 'Agregar parada' : 'Nuevo viaje'}</h1>
      </header>

      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <form className="m-card m-rutas-form" onSubmit={(e) => void alEnviar(e)}>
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

        <button
          className="btn-primary"
          type="submit"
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
        <p className="hint">
          {viajeAbiertoDelCamion
            ? 'Si la dirección no se puede ubicar, la parada se agrega igual y queda pendiente de revisión. Desde el detalle del viaje se ubica, se quita o se cambia el orden.'
            : 'Si la dirección no se puede ubicar, el viaje se crea igual y el destino queda pendiente de revisión: se ubica desde el detalle del viaje.'}
        </p>
      </form>
    </section>
  );
}
