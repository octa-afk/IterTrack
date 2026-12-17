import { useNavigate, useOutletContext, useSearchParams } from 'react-router-dom';
import { STATUS, ago, rumboCardinal, type SortKey } from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import type { MobileOutletContext } from './context';
import { Icon } from './icons';
import { Segmentos } from './Segmentos';
import MobileTruckDetail from './MobileTruckDetail';
import { StateIcon } from '../components/StateIcon';
import { Select } from '../components/Select';

const FILTROS = [
  { value: 'all', label: 'Todos' },
  { value: 'move', label: 'En movimiento' },
  { value: 'idle', label: 'Detenidos' },
  { value: 'stop', label: 'Apagados' },
] as const;

const ORDENES: { value: SortKey; label: string }[] = [
  { value: 'plate', label: 'Patente' },
  { value: 'speed', label: 'Velocidad' },
  { value: 'fuel', label: 'Combustible' },
  { value: 'updated', label: 'Última señal' },
  { value: 'driver', label: 'Chofer' },
];

/*
 * Camiones en móvil. El detalle usa `?truck=<id>` en lugar de una ruta propia
 * (por ejemplo `/fleet/:id`) porque FastAPI sólo sirve la SPA en `/fleet`: un
 * path nuevo daría 404 al recargar.
 */
export default function MobileFleetPage() {
  const [params] = useSearchParams();
  const truckId = Number(params.get('truck'));
  const { trucks, visibleTrucks, filters, setFilter, ready, fleetError } =
    useDashboard();
  const { openDrawer } = useOutletContext<MobileOutletContext>();
  const navigate = useNavigate();

  if (params.get('truck') !== null && Number.isFinite(truckId)) {
    return <MobileTruckDetail id={truckId} />;
  }

  const cambiarFiltro = (status: (typeof FILTROS)[number]['value']) => {
    setFilter({ status, view: 'all' });
  };

  const dirLabel =
    filters.dir === 'asc'
      ? 'Orden ascendente; cambiar a descendente'
      : 'Orden descendente; cambiar a ascendente';

  return (
    <section className="m-screen">
      <header className="m-appbar">
        <button
          className="m-btn-round"
          type="button"
          onClick={openDrawer}
          aria-label="Abrir menú"
        >
          <Icon name="menu" />
        </button>
        <h1>Camiones</h1>
        <span className="m-count" role="status">
          {visibleTrucks.length} de {trucks.length}
        </span>
      </header>

      <Segmentos
        label="Filtrar por estado"
        activa={filters.view === 'alert' ? 'alert' : filters.status}
      >
        {FILTROS.map((filtro) => (
          <button
            key={filtro.value}
            className="m-chip"
            type="button"
            aria-pressed={filters.status === filtro.value && filters.view === 'all'}
            onClick={() => cambiarFiltro(filtro.value)}
          >
            {filtro.label}
          </button>
        ))}
        <button
          className="m-chip"
          type="button"
          aria-pressed={filters.view === 'alert'}
          onClick={() => setFilter({ view: 'alert', status: 'all' })}
        >
          Solo alertas
        </button>
      </Segmentos>

      <div className="m-flota-filtros">
        <div className="m-searchbar m-searchbar--fija" role="search">
          <span className="m-searchbar__icon">
            <Icon name="search" size={20} />
          </span>
          <input
            type="search"
            aria-label="Buscar patente, chofer o ruta"
            placeholder="Buscar"
            value={filters.q}
            onChange={(event) => setFilter({ q: event.target.value })}
          />
        </div>
        <div className="m-flota-orden">
          <Select
            value={filters.sort}
            onChange={(sort) => setFilter({ sort: sort as SortKey })}
            label="Ordenar por"
            opciones={ORDENES}
          />
          <button
            className="m-sort-dir"
            type="button"
            aria-label={dirLabel}
            title={dirLabel}
            onClick={() => setFilter({ dir: filters.dir === 'asc' ? 'desc' : 'asc' })}
          >
            <Icon name={filters.dir === 'asc' ? 'arrowUp' : 'arrowDown'} size={18} />
          </button>
        </div>
      </div>

      <div className="m-list">
        {!visibleTrucks.length && (
          <p className="m-empty" role="status">
            {trucks.length
              ? 'Ningún camión coincide con los filtros.'
              : !ready
                ? 'Cargando la flota…'
                : fleetError
                  ? 'No se pudo cargar la flota. Reintentando…'
                  : 'Todavía no hay camiones en la flota.'}
          </p>
        )}
        {visibleTrucks.map((truck) => {
          const estado = truck.active
            ? STATUS[truck.status]
            : { label: 'Inactivo' };
          return (
            <button
              key={truck.id}
              className="m-card"
              type="button"
              onClick={() => navigate(`/fleet?truck=${truck.id}`)}
            >
              <div className="m-card__head">
                <StateIcon kind={truck.active ? truck.status : 'stop'} />
                <span className="m-card__title">{truck.plate}</span>
                <span className="m-card__meta">{estado.label}</span>
                <Icon name="chevronRight" size={18} />
              </div>
              <div className="m-card__grid">
                <div>
                  <div className="m-label">Velocidad</div>
                  <div className="m-value">
                    <b>{truck.active && truck.status !== 'stop' ? truck.speed : '—'}</b> km/h
                  </div>
                </div>
                <div>
                  <div className="m-label">Último reporte</div>
                  <div className="m-value">
                    {truck.updated ? ago(truck.updated) : 'Sin señal'}
                  </div>
                </div>
                <div className="m-card__heading">
                  <div className="m-label">Rumbo</div>
                  <div className="m-value">
                    {truck.updated ? `${Math.round(truck.heading)}° ${rumboCardinal(truck.heading)}` : '—'}
                  </div>
                </div>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
