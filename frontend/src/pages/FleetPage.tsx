import { STATUS, ago, type SortKey, type TruckStatus } from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import { UnitPanel } from '../components/UnitPanel';
import { FilasCarga } from '../components/FilasCarga';
import { Hoja } from '../components/Hoja';
import { Pildoras } from '../components/Pildoras';
import { FleetSearch } from '../components/FleetSearch';
import { StateIcon } from '../components/StateIcon';

/*
 * Camiones: la flota completa en tabla. Reusa el store y los filtros del
 * panel (búsqueda, estado, orden) en lugar de crear otro estado.
 * Usa `.section-page` y no `.grid`: el layout del panel es `display:contents`
 * para el mapa full-screen y dejaría esta tarjeta en la columna del sidebar.
 */
const CHIP_OPTIONS = [
  { value: 'all', label: 'Todos' },
  { value: 'move', label: 'En movimiento' },
  { value: 'idle', label: 'Detenidos' },
  { value: 'stop', label: 'Apagados' },
] as const;

const COLUMNS: { key: SortKey | null; label: string; numeric?: boolean }[] = [
  { key: 'plate', label: 'Patente' },
  { key: null, label: 'Estado' },
  { key: 'speed', label: 'Velocidad', numeric: true },
  { key: 'updated', label: 'Último reporte' },
  { key: null, label: 'Rumbo', numeric: true },
];

export default function FleetPage() {
  const { trucks, visibleTrucks, selectedId, filters, select, setFilter, ready } = useDashboard();

  const ordenar = (key: SortKey) => {
    if (filters.sort === key) {
      setFilter({ dir: filters.dir === 'asc' ? 'desc' : 'asc' });
      return;
    }
    setFilter({ sort: key, dir: key === 'plate' ? 'asc' : 'desc' });
  };

  return (
    <Hoja
      titulo="Camiones"
      cuenta={`${visibleTrucks.length} de ${trucks.length}`}
      barra={
        <>
          <FleetSearch />
          <Pildoras
            etiqueta="Filtrar por estado"
            opciones={CHIP_OPTIONS}
            valor={filters.status}
            onElegir={(status) => setFilter({ status: status as 'all' | TruckStatus })}
          />
        </>
      }
      lado={<UnitPanel key={selectedId ?? 'nada'} />}
    >
        <div className="fleet-wrap">
          <table className="fleet-table">
            <thead>
              <tr>
                {COLUMNS.map((col) => {
                  const activa = col.key !== null && filters.sort === col.key;
                  return (
                    <th
                      key={col.label}
                      className={col.numeric ? 'num' : undefined}
                      aria-sort={
                        activa
                          ? filters.dir === 'asc'
                            ? 'ascending'
                            : 'descending'
                          : undefined
                      }
                    >
                      {col.key ? (
                        <button type="button" onClick={() => ordenar(col.key as SortKey)}>
                          {col.label}
                          <span aria-hidden="true">
                            {activa ? (filters.dir === 'asc' ? '▲' : '▼') : ''}
                          </span>
                        </button>
                      ) : (
                        col.label
                      )}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {!ready && <FilasCarga columnas={COLUMNS.length} />}
              {ready && !visibleTrucks.length && (
                <tr>
                  <td className="empty" colSpan={COLUMNS.length}>
                    {trucks.length
                      ? 'Ningún camión coincide con los filtros.'
                      : 'Todavía no hay camiones en la flota.'}
                  </td>
                </tr>
              )}
              {visibleTrucks.map((truck) => (
                <tr
                  key={truck.id}
                  className={truck.id === selectedId ? 'sel' : undefined}
                  tabIndex={0}
                  aria-selected={truck.id === selectedId}
                  onClick={() => select(truck.id)}
                  onKeyDown={(e) => {
                    if (e.key !== 'Enter' && e.key !== ' ') return;
                    e.preventDefault();
                    select(truck.id);
                  }}
                >
                  <td className="plate">
                    {truck.plate}
                    {!truck.active && <span className="badge-off">Inactivo</span>}
                  </td>
                  <td>
                    <span className="estado">
                      <StateIcon kind={truck.active ? truck.status : 'stop'} />
                      {truck.active ? STATUS[truck.status].label : 'Sin telemetría'}
                    </span>
                  </td>
                  <td className="num">
                    {truck.active && truck.updated ? `${truck.speed} km/h` : '—'}
                  </td>
                  <td>{truck.updated ? ago(truck.updated) : 'Sin señal'}</td>
                  <td className="num">{truck.updated ? `${Math.round(truck.heading)}°` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
    </Hoja>
  );
}
