import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { TripStop } from '../api/types';
import { STATUS, ago, formatDistance, formatMinutes, rumboCardinal } from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import { useNextStop } from '../state/useNextStop';
import { useSeguimientoViaje } from '../state/seguimientoViaje';
import { StateIcon } from './StateIcon';

/*
 * «Detalle de unidad» de la sección Camiones: el camión elegido con sus
 * métricas, la próxima parada y las paradas del viaje abierto. No dibuja mapa:
 * un segundo mapa costaba otro contexto WebGL y más tiles por una vista que ya
 * está en el panel. Comparte el seguimiento del viaje con el mapa y con
 * `TruckDetail`, así que no agrega pedidos.
 */
/* Con más paradas que esto, las completadas se pliegan en una sola fila para que la
   próxima y las que faltan sigan a la vista sin scroll. */
const PARADAS_VISIBLES = 5;

const ESTADO_PARADA: Record<string, string> = {
  pending: 'Pendiente',
  arrived: 'En el lugar',
  delivered: 'Completada',
};

function textoParada(stop: TripStop): string {
  return stop.receiver ? `${stop.receiver} · ${stop.address}` : stop.address;
}

export function UnitPanel() {
  const { selectedTruck: truck, role, select } = useDashboard();
  const navigate = useNavigate();
  const puedeAsignar = role === 'org_admin' || role === 'platform_admin';
  const nextStop = useNextStop(truck?.id ?? null, truck?.lat ?? null, truck?.lng ?? null);
  const seguimiento = useSeguimientoViaje(truck?.id ?? null);
  /* Camión cuyas completadas están desplegadas: al cambiar de camión vuelven a plegarse. */
  const [desplegadoDe, setDesplegadoDe] = useState<number | null>(null);

  if (!truck) {
    return (
      <div className="unit">
        <div className="unit-empty">Elegí un camión de la tabla para ver su detalle.</div>
      </div>
    );
  }

  const estado = truck.active ? STATUS[truck.status].label : 'Inactivo';
  const paradas = [...(seguimiento?.viaje?.stops ?? [])].sort((a, b) => a.seq - b.seq);
  const proxima =
    nextStop?.state === 'ok'
      ? paradas.find((s) => s.seq === nextStop.stopSeq)
      : paradas.find((s) => s.status !== 'delivered');
  const hechas = paradas.filter((s) => s.status === 'delivered').length;
  const colapsar = paradas.length > PARADAS_VISIBLES && hechas > 1;
  const desplegado = desplegadoDe === truck.id;
  const visibles =
    colapsar && !desplegado ? paradas.filter((s) => s.status !== 'delivered') : paradas;
  /* Las paradas llegan antes que la ruta: mientras tanto no es «sin ruta», es que falta. */
  const calculandoRuta =
    !!seguimiento?.viaje &&
    !seguimiento.ruta &&
    !seguimiento.sinRuta &&
    paradas.some((s) => s.status === 'pending' && s.lat !== null && s.lng !== null);
  const sinViaje = nextStop?.state === 'no-trip' || (seguimiento?.cargado && !seguimiento.viaje);

  const verEnMapa = () => {
    select(truck.id);
    navigate('/map');
  };

  return (
    <div className="unit">
      <header className="unit-h">
        <span className="unit-cap">Detalle de unidad</span>
        <h3>Camión {truck.plate}</h3>
        <span className="unit-estado">
          <StateIcon kind={truck.active ? truck.status : 'stop'} />
          {estado}
        </span>
        <span className="unit-upd">
          Última actualización: {truck.updated ? ago(truck.updated) : 'sin señal'}
        </span>
      </header>

      <div className="unit-body">
        <dl className="unit-datos">
          <div>
            <dt>Velocidad</dt>
            <dd>{truck.active && truck.status !== 'stop' ? `${truck.speed} km/h` : '—'}</dd>
          </div>
          <div>
            <dt>Rumbo</dt>
            <dd>
              {truck.updated ? `${Math.round(truck.heading)}° ${rumboCardinal(truck.heading)}` : '—'}
            </dd>
          </div>
          <div>
            <dt>Chofer</dt>
            <dd className={truck.driver ? undefined : 'unit-vacio'}>{truck.driver || 'Sin asignar'}</dd>
          </div>
          <div>
            <dt>Combustible</dt>
            <dd className={truck.fuel != null ? undefined : 'unit-vacio'}>
              {truck.fuel != null ? `${truck.fuel}%` : 'Sin dato'}
            </dd>
          </div>
        </dl>

        <section className="unit-stops" aria-label="Paradas del viaje">
          {sinViaje ? (
            <>
              <span className="unit-cap">Paradas</span>
              <p className="unit-none">Sin viaje abierto</p>
              {puedeAsignar && (
                <button
                  type="button"
                  className="dc-add-route"
                  onClick={() => navigate(`/viajes?camion=${truck.id}`)}
                >
                  Agregar ruta
                </button>
              )}
            </>
          ) : paradas.length > 0 ? (
            <>
              <span className="unit-cap">
                Paradas · {hechas} de {paradas.length}
              </span>
              <ol className="unit-tl">
                {colapsar && (
                  <li data-e="done">
                    <span className="unit-mk" aria-hidden="true">
                      <svg viewBox="0 0 24 24">
                        <path d="M6 12.5l4 4 8-9" />
                      </svg>
                    </span>
                    <div className="unit-st">
                      <button
                        type="button"
                        className="unit-colapsa"
                        aria-expanded={desplegado}
                        onClick={() => setDesplegadoDe(desplegado ? null : truck.id)}
                      >
                        <b>
                          {hechas} {hechas === 1 ? 'parada completada' : 'paradas completadas'}
                        </b>
                        <svg viewBox="0 0 24 24" aria-hidden="true">
                          <path d="M6 9.5l6 6 6-6" />
                        </svg>
                      </button>
                    </div>
                  </li>
                )}
                {visibles.map((stop) => {
                  const esProxima = stop.id === proxima?.id && stop.status !== 'delivered';
                  const hecha = stop.status === 'delivered';
                  const estadoParada = esProxima ? 'next' : hecha ? 'done' : 'todo';
                  return (
                    <li key={stop.id} data-e={estadoParada}>
                      <span className="unit-mk" aria-hidden="true">
                        {hecha && (
                          <svg viewBox="0 0 24 24">
                            <path d="M6 12.5l4 4 8-9" />
                          </svg>
                        )}
                      </span>
                      <div className="unit-st">
                        {esProxima && (
                          <div className="unit-st-top">
                            <span className="unit-prox">Próxima</span>
                            {nextStop?.state === 'ok' && (
                              <span className="unit-min">{formatMinutes(nextStop.durationS)}</span>
                            )}
                          </div>
                        )}
                        <b className="unit-dir" title={textoParada(stop)}>
                          {stop.address}
                        </b>
                        <span className="unit-sub">
                          {esProxima
                            ? nextStop?.state === 'ok'
                              ? `${formatDistance(nextStop.distanceM)} de distancia`
                              : calculandoRuta
                                ? 'Calculando ruta…'
                                : 'Sin ruta disponible'
                            : (ESTADO_PARADA[stop.status] ?? 'Pendiente')}
                        </span>
                        {stop.receiver && <span className="unit-addr">{stop.receiver}</span>}
                      </div>
                    </li>
                  );
                })}
              </ol>
            </>
          ) : null}
        </section>
      </div>

      <footer className="unit-f">
        <button type="button" className="unit-mapa" onClick={verEnMapa}>
          Ver en mapa
        </button>
      </footer>
    </div>
  );
}
