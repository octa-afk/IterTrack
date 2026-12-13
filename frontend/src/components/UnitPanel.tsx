import { useNavigate } from 'react-router-dom';
import { STATUS, ago, rumboCardinal } from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import { useSeguimientoViaje } from '../state/seguimientoViaje';
import { StateIcon } from './StateIcon';
import { StopTimeline } from './StopTimeline';

/*
 * «Detalle de unidad» de la sección Camiones: el camión elegido con sus
 * métricas, la próxima parada y las paradas del viaje abierto. No dibuja mapa:
 * un segundo mapa costaba otro contexto WebGL y más tiles por una vista que ya
 * está en el panel. Comparte el seguimiento del viaje con el mapa y con
 * `TruckDetail`, así que no agrega pedidos.
 */
export function UnitPanel() {
  const { selectedTruck: truck, role, select } = useDashboard();
  const navigate = useNavigate();
  const puedeAsignar = role === 'org_admin' || role === 'platform_admin';
  const seguimiento = useSeguimientoViaje(truck?.id ?? null);
  if (!truck) {
    return (
      <div className="unit">
        <div className="unit-empty">Elegí un camión de la tabla para ver su detalle.</div>
      </div>
    );
  }

  const estado = truck.active ? STATUS[truck.status].label : 'Inactivo';
  const paradas = seguimiento?.viaje?.stops ?? [];
  const sinViaje = !!seguimiento?.cargado && !seguimiento.viaje;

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
                Paradas · {paradas.filter((p) => p.status === 'delivered').length} de {paradas.length}
              </span>
              <StopTimeline key={truck.id} stops={paradas} truck={truck} />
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
