import { useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { StopTimeline } from '../components/StopTimeline';
import { StateIcon } from '../components/StateIcon';
import { STATUS, ago, formatDistance, formatMinutes, rumboCardinal } from '../lib/trucks';
import { useSeguimientoViaje } from '../state/seguimientoViaje';
import { useDashboard } from '../state/useDashboard';
import { useNextStop } from '../state/useNextStop';
import { Sparkline } from '../components/Sparkline';
import { CabeceraDetalle, Grupo, Pie } from './Piezas';

/*
 * Detalle del camión (`/fleet?truck=<id>`). Se reusa el mismo contexto que el
 * resto: `select` trae el historial real para el gráfico y `useNextStop` da la
 * distancia y el tiempo hasta la próxima parada del viaje abierto.
 */
export default function MobileTruckDetail({ id }: { id: number }) {
  const { trucks, ready, fleetError, role, select } = useDashboard();
  const navigate = useNavigate();
  /* Desde un viaje se vuelve al viaje; desde cualquier otro lado, a la lista. */
  const desdeViaje = (useLocation().state as { desdeViaje?: boolean } | null)?.desdeViaje;
  const truck = trucks.find((item) => item.id === id) ?? null;
  const nextStop = useNextStop(truck?.id ?? null, truck?.lat ?? null, truck?.lng ?? null);

  const seguimiento = useSeguimientoViaje(truck?.id ?? null);
  const puedeAsignar = role === 'org_admin' || role === 'platform_admin';
  const paradas = seguimiento?.viaje?.stops ?? [];
  const sinViaje = !!seguimiento?.cargado && !seguimiento.viaje;

  // `select` escribe el historial sobre la flota ya cargada: si se llama antes
  // del primer refresh del provider, `prev` está vacío y el resultado se
  // descarta. Por eso se espera a `ready`.
  const selectRef = useRef(select);
  const pedidoRef = useRef<number | null>(null);
  useEffect(() => {
    selectRef.current = select;
  });
  useEffect(() => {
    if (!ready || pedidoRef.current === id) return;
    pedidoRef.current = id;
    selectRef.current(id);
  }, [id, ready]);

  const estado = truck
    ? truck.active
      ? STATUS[truck.status]
      : { label: 'Inactivo' }
    : null;

  return (
    <section className="m-screen">
      <CabeceraDetalle
        titulo={truck?.plate ?? (!ready ? 'Cargando…' : fleetError ? 'Sin datos' : 'No encontrado')}
        sub={
          truck &&
          estado && (
            <>
              <StateIcon kind={truck.active ? truck.status : 'stop'} />
              {estado.label} · {truck.updated ? ago(truck.updated) : 'sin señal'}
            </>
          )
        }
        volver={() => (desdeViaje ? navigate(-1) : navigate('/fleet'))}
        etiquetaVolver={desdeViaje ? 'Volver al viaje' : 'Volver a camiones'}
      />

      {truck ? (
        <>
          <div className="m-grupo">
            <div className="m-grupo__caja">
              <div className="m-veloc">
                <b>{truck.active && truck.status !== 'stop' ? truck.speed : '—'}</b>
                <span>km/h</span>
                {truck.updated ? (
                  <span className="m-veloc__rumbo">
                    <svg
                      width="14"
                      height="14"
                      viewBox="0 0 24 24"
                      fill="var(--m-primary)"
                      style={{ transform: `rotate(${truck.heading}deg)` }}
                      aria-hidden="true"
                    >
                      <path d="M12 2.5l7.5 19-7.5-4.4-7.5 4.4z" />
                    </svg>
                    {Math.round(truck.heading)}° {rumboCardinal(truck.heading)}
                  </span>
                ) : null}
              </div>
              {truck.history.length > 1 && (
                <div className="m-veloc__grafico">
                  <Sparkline data={truck.history} />
                </div>
              )}
              <dl className="m-datos">
                <div>
                  <dt>Chofer</dt>
                  <dd>{truck.driver || '—'}</dd>
                </div>
                <div>
                  <dt>Combustible</dt>
                  <dd>{truck.fuel != null ? `${truck.fuel}%` : '—'}</dd>
                </div>
              </dl>
            </div>
          </div>

          {paradas.length > 0 && (
            <div className="m-rutas">
              <Grupo>
                <div className="m-paradas">
                  <StopTimeline key={truck.id} stops={paradas} truck={truck} movil />
                </div>
                {nextStop?.state === 'ok' && (
                  <p className="m-proxima">
                    Próxima parada a {formatDistance(nextStop.distanceM)} ·{' '}
                    {formatMinutes(nextStop.durationS)}
                  </p>
                )}
              </Grupo>
            </div>
          )}
          {sinViaje && <p className="m-empty">Sin viaje abierto.</p>}

          <Pie>
            {sinViaje && puedeAsignar && (
              <button
                className="m-pie__sec"
                type="button"
                onClick={() => navigate(`/viajes?camion=${truck.id}`)}
              >
                Agregar ruta
              </button>
            )}
            <button
              className="m-pie__btn"
              type="button"
              onClick={() => {
                select(id);
                navigate('/map');
              }}
            >
              Ver en el mapa
            </button>
          </Pie>
        </>
      ) : (
        <p className="m-empty" role="status">
          {!ready
            ? 'Cargando el camión…'
            : fleetError
              ? 'No se pudo cargar la flota. Reintentando…'
              : 'Ese camión no está en tu flota.'}
        </p>
      )}
    </section>
  );
}
