import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { DateTimePicker } from '../components/DateTimePicker';
import { DestinationInput } from '../components/DestinationInput';
import { FilasCarga } from '../components/FilasCarga';
import { Hoja } from '../components/Hoja';
import { Pildoras } from '../components/Pildoras';
import { RowMenu } from '../components/RowMenu';
import { Select } from '../components/Select';
import { Toast } from '../components/Toast';
import { StateIcon } from '../components/StateIcon';
import { StopTimeline } from '../components/StopTimeline';
import {
  ESTADOS,
  HORA_LOCAL,
  ICONO_ESTADO,
  useTrips,
  valorLocalPorDefecto,
} from '../state/useTrips';

const FILTROS = [
  { value: 'all', label: 'Todos' },
  { value: 'in_progress', label: 'En curso' },
  { value: 'planned', label: 'Planificados' },
  { value: 'done', label: 'Terminados' },
  { value: 'cancelled', label: 'Cancelados' },
] as const;

/*
 * Rutas: viajes con destinos. El formulario sólo existe para `org_admin`
 * porque crear un viaje es escritura; `member` ve la lista y nada más.
 */
export default function TripsPage() {
  const {
    puedeEditar,
    trips,
    chargers,
    camiones,
    error,
    setError,
    aviso,
    setAviso,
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
    setChargerId,
    chargerSeleccionado,
    setTruckId,
    truckSeleccionado,
    viajeAbiertoDe,
    viajeAbiertoDelCamion,
    numeroDeParada,
    moverParada,
    quitarParada,
    ubicarParada,
    moviendo,
    cargando,
    ocupados,
    destino,
    setDestino,
    setElegido,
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
  } = useTrips();

  const viajeSelAbierto =
    !!viajeSel && (viajeSel.status === 'planned' || viajeSel.status === 'in_progress');
  /* Sólo el viaje que recibiría la parada: el abierto más reciente de su camión. */
  const puedeSumarParada =
    puedeEditar &&
    !!viajeSel &&
    viajeSel.truck_id !== null &&
    viajeAbiertoDe(viajeSel.truck_id)?.id === viajeSel.id;

  /* El formulario se abre a pedido; «Agregar ruta» desde un camión llega con `?camion=`. */
  const [params] = useSearchParams();
  const [formAbierto, setFormAbierto] = useState(() => params.has('camion'));

  const [busqueda, setBusqueda] = useState('');
  const [estado, setEstado] = useState<(typeof FILTROS)[number]['value']>('all');
  const texto = busqueda.trim().toLowerCase();
  const visibles = trips.filter(
    (trip) =>
      (estado === 'all' || trip.status === estado) &&
      (!texto ||
        `${nombreDador(trip.charger_id)} ${patente(trip.truck_id)}`.toLowerCase().includes(texto)),
  );

  /* «Agregar parada» cierra el detalle: el foco sigue en el destino del formulario. */
  const formRef = useRef<HTMLFormElement>(null);
  const irAlDestino = useRef(false);
  useEffect(() => {
    if (!irAlDestino.current || !formRef.current) return;
    irAlDestino.current = false;
    formRef.current.querySelector<HTMLInputElement>('.dest input')?.focus();
  }, [viajeAbierto, formAbierto]);

  return (
    <Hoja
      titulo="Rutas"
      cuenta={`${visibles.length} de ${trips.length} viajes`}
      accion={
        puedeEditar && (
          <button
            type="button"
            className="hoja-primario"
            onClick={() => {
              setViajeAbierto(null);
              setFormAbierto(true);
            }}
          >
            + Nuevo viaje
          </button>
        )
      }
      barra={
        <>
          <label className="fleet-search">
            <input
              type="search"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar dador o patente"
              aria-label="Buscar dador o patente"
            />
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="11" cy="11" r="7" />
              <path d="M21 21l-4.3-4.3" />
            </svg>
          </label>
          <Pildoras etiqueta="Filtrar por estado" opciones={FILTROS} valor={estado} onElegir={setEstado} />
        </>
      }
      lado={
        <>
      {viajeSel && (
        <aside key={viajeSel.id} className="trip-detail" aria-label="Recorrido del viaje">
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
              <StopTimeline
                key={viajeSel.id}
                stops={viajeSel.stops}
                truck={camionDelViaje ?? null}
                onMover={
                  puedeEditar && viajeSelAbierto
                    ? (stopId, paso) => void moverParada(viajeSel.id, stopId, paso)
                    : undefined
                }
                onQuitar={
                  puedeEditar && viajeSelAbierto
                    ? (stop) => quitarParada(viajeSel.id, stop)
                    : undefined
                }
                onUbicar={
                  puedeEditar && viajeSelAbierto
                    ? (stop, punto) => ubicarParada(viajeSel.id, stop, punto)
                    : undefined
                }
                moviendo={moviendo}
              />
            ) : (
              <p className="noSel">Este viaje todavía no tiene destinos.</p>
            )}
          </div>
          {puedeSumarParada && (
            <footer className="unit-f">
              <button
                type="button"
                className="unit-mapa"
                onClick={() => {
                  setTruckId(String(viajeSel.truck_id));
                  irAlDestino.current = true;
                  setFormAbierto(true);
                  setViajeAbierto(null);
                }}
              >
                Agregar parada
              </button>
            </footer>
          )}
        </aside>
      )}

      {!viajeSel && !(puedeEditar && formAbierto) && (
        <p className="hoja-vacio">Elegí un viaje de la tabla para ver su recorrido.</p>
      )}

      {!viajeSel && puedeEditar && formAbierto && (
        <div className="form-card">
          <div className="card-h">
            <h3>{viajeAbiertoDelCamion ? 'Agregar parada' : 'Nuevo viaje'}</h3>
            <button
              type="button"
              className="trip-detail-x"
              aria-label="Cerrar el formulario"
              title="Cerrar"
              onClick={() => setFormAbierto(false)}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          </div>
          <form ref={formRef} className="trip-form" onSubmit={(e) => void enviar(e)}>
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
            )}

            <div className="field">
              <span>Camión del depósito</span>
              <Select
                value={truckSeleccionado}
                onChange={setTruckId}
                label="Camión del depósito"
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
                  {HORA_LOCAL(viajeAbiertoDelCamion.departure_at)}: el destino se agrega al final
                  como parada {numeroDeParada}.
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
        </div>
      )}
        </>
      }
    >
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
              {cargando && <FilasCarga columnas={5} />}
              {!cargando && !visibles.length && (
                <tr>
                  <td className="empty" colSpan={5}>
                    {trips.length
                      ? 'Ningún viaje coincide con los filtros.'
                      : puedeEditar
                        ? 'Todavía no hay viajes. Creá el primero con «Nuevo viaje».'
                        : 'Todavía no hay viajes cargados.'}
                  </td>
                </tr>
              )}
              {visibles.map((trip) => {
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
    </Hoja>
  );
}
