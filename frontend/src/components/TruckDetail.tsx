import { useNavigate } from 'react-router-dom';
import { STATUS, ago, formatDistance, formatMinutes, rumboCardinal } from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import { useNextStop } from '../state/useNextStop';
import { Sparkline } from './Sparkline';
import { StateIcon } from './StateIcon';

/*
 * Panel del camión actual. Misma distribución que la referencia: encabezado con
 * patente y estado, una grilla 2x2 de métricas y, a la derecha, lo que falta
 * hasta la próxima parada con el historial de velocidad debajo. Vive sobre el
 * mapa (`.detailcard` lo posiciona en el layout del panel) y también lo reusa la
 * sección Camiones dentro de una columna.
 *
 * En el panel va como tarjeta debajo del listado de flota (`MapPage`).
 */
export function TruckDetail() {
  const { selectedTruck: truck, role } = useDashboard();
  const navigate = useNavigate();
  const puedeAsignar = role === 'org_admin' || role === 'platform_admin';
  const nextStop = useNextStop(truck?.id ?? null, truck?.lat ?? null, truck?.lng ?? null);
  const estado = truck
    ? truck.active
      ? STATUS[truck.status]
      : { label: 'Inactivo' }
    : null;

  const cuerpo = (
      <div className="detail" id="detail">
        {!truck || !estado ? (
          <div className="noSel">
            Elegí un camión en el mapa o en la lista para ver su detalle.
          </div>
        ) : (
          <>
            <div className="dc-h">
              <b>{truck.plate}</b>
              <span className="dc-estado">
                <StateIcon kind={truck.active ? truck.status : 'stop'} />
                <span>
                  {estado.label} · {truck.updated ? ago(truck.updated) : 'Sin señal'}
                </span>
              </span>
            </div>

            <div className="dc-body">
              <div className="dc-tiles">
                <div className="dc-tile">
                  <span>Velocidad (km/h)</span>
                  <b className="big">
                    {truck.active && truck.status !== 'stop' ? truck.speed : '—'}
                  </b>
                </div>
                <div className="dc-tile">
                  <span>Combustible</span>
                  <b>{truck.fuel != null ? `${truck.fuel}%` : '—'}</b>
                </div>
                <div className="dc-tile">
                  <span>Chofer</span>
                  <b title={truck.driver || undefined}>{truck.driver || '—'}</b>
                </div>
                <div className="dc-tile">
                  <span>Rumbo</span>
                  <b>
                    {truck.updated ? (
                      <>
                        <svg
                          className="dc-rumbo"
                          viewBox="0 0 24 24"
                          aria-hidden="true"
                          style={{ transform: `rotate(${truck.heading}deg)` }}
                        >
                          <path d="M12 2.5l7.5 19-7.5-4.4-7.5 4.4z" />
                        </svg>
                        {Math.round(truck.heading)}° {rumboCardinal(truck.heading)}
                      </>
                    ) : (
                      '—'
                    )}
                  </b>
                </div>
              </div>

              <div className="dc-trip">
                <div className="dc-trip-h">
                  Próxima parada
                  {nextStop?.state === 'ok' && <span> · parada {nextStop.stopSeq}</span>}
                </div>
                {nextStop?.state === 'ok' ? (
                  <div className="dc-trip-st">
                    <span>
                      <b>{formatDistance(nextStop.distanceM)}</b>
                    </span>
                    <span>
                      <b>{formatMinutes(nextStop.durationS)}</b>
                    </span>
                  </div>
                ) : (
                  <p className="dc-trip-none">
                    {nextStop?.state === 'no-trip'
                      ? 'Sin viaje abierto'
                      : nextStop?.state === 'no-route'
                        ? 'Sin ruta disponible'
                        : ''}
                  </p>
                )}
                {nextStop?.state === 'no-trip' && puedeAsignar && (
                  /* Un camión que todavía no salió: lleva directo al formulario
                     de Rutas con este camión ya elegido. */
                  <button
                    type="button"
                    className="dc-add-route"
                    onClick={() => navigate(`/viajes?camion=${truck.id}`)}
                  >
                    Agregar ruta
                  </button>
                )}
                {truck.history.length > 1 && <Sparkline data={truck.history} />}
              </div>
            </div>
          </>
        )}
      </div>
  );

  return <div className="card detailcard">{cuerpo}</div>;
}
