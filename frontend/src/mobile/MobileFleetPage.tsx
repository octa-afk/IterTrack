import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { StateIcon } from '../components/StateIcon';
import {
  DEFAULT_FILTERS,
  STATUS,
  ago,
  filterAndSortTrucks,
  type Filters,
  type SortKey,
  type TruckState,
} from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import { Buscador, Cabecera, Fila, FilasEspera, Grupo } from './Piezas';
import { Segmentos } from './Segmentos';
import MobileTruckDetail from './MobileTruckDetail';

const FILTROS = [
  { value: 'all', label: 'Todos' },
  { value: 'move', label: 'En movimiento' },
  { value: 'idle', label: 'Detenidos' },
  { value: 'stop', label: 'Apagados' },
] as const;

const ORDENES: { value: `${SortKey}:${Filters['dir']}`; label: string }[] = [
  { value: 'plate:asc', label: 'Patente, de la A a la Z' },
  { value: 'plate:desc', label: 'Patente, de la Z a la A' },
  { value: 'speed:desc', label: 'Más rápidos primero' },
  { value: 'speed:asc', label: 'Más lentos primero' },
  { value: 'updated:desc', label: 'Señal más nueva primero' },
  { value: 'updated:asc', label: 'Señal más vieja primero' },
  { value: 'fuel:asc', label: 'Menos combustible primero' },
  { value: 'fuel:desc', label: 'Más combustible primero' },
  { value: 'driver:asc', label: 'Chofer' },
];

/*
 * Camiones en móvil. El detalle usa `?truck=<id>` en lugar de una ruta propia
 * (por ejemplo `/fleet/:id`) porque FastAPI sólo sirve la SPA en `/fleet`: un
 * path nuevo daría 404 al recargar.
 *
 * Los filtros son propios de esta pantalla: los del mapa no cambian. «Alertas»
 * del menú entra con `?ver=alertas`.
 */
export default function MobileFleetPage() {
  const [params, setParams] = useSearchParams();
  const truckId = Number(params.get('truck'));
  const { trucks, ready, fleetError } = useDashboard();
  const navigate = useNavigate();
  const [filtros, setFiltros] = useState<Filters>(DEFAULT_FILTERS);
  const soloAlertas = params.get('ver') === 'alertas';

  if (params.get('truck') !== null && Number.isFinite(truckId)) {
    return <MobileTruckDetail id={truckId} />;
  }

  const visibles = filterAndSortTrucks(trucks, {
    ...filtros,
    status: soloAlertas ? 'all' : filtros.status,
    view: soloAlertas ? 'alert' : 'all',
  });
  const enAlerta = visibles.filter((t) => t.status === 'alert');
  const resto = visibles.filter((t) => t.status !== 'alert');

  const elegir = (status: Filters['status']) => {
    setFiltros((f) => ({ ...f, status }));
    if (soloAlertas) setParams({}, { replace: true });
  };

  const fila = (truck: TruckState) => (
    <Fila
      key={truck.id}
      icono={<StateIcon kind={truck.active ? truck.status : 'stop'} />}
      titulo={truck.plate}
      sub={`${
        !truck.active
          ? 'Inactivo'
          : truck.status === 'alert'
            ? 'Exceso de velocidad'
            : STATUS[truck.status].label
      } · ${truck.updated ? ago(truck.updated) : 'sin señal'}`}
      valor={
        truck.active && truck.status !== 'stop' ? (
          <>
            {truck.speed}
            <small>km/h</small>
          </>
        ) : (
          '—'
        )
      }
      onClick={() => navigate(`/fleet?truck=${truck.id}`)}
    />
  );

  return (
    <section className="m-screen">
      <Cabecera
        titulo="Camiones"
        cuenta={
          !ready
            ? undefined
            : visibles.length === trucks.length
              ? `${trucks.length} en la flota`
              : `${visibles.length} de ${trucks.length}`
        }
      />

      <Buscador
        valor={filtros.q}
        onCambiar={(q) => setFiltros((f) => ({ ...f, q }))}
        texto="Patente o chofer"
      >
        {/* Select nativo invisible sobre el botón: en el teléfono abre su propio selector. */}
        <span className="m-orden">
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
            <path d="M7 5v14M4 16l3 3 3-3M17 19V5M14 8l3-3 3 3" />
          </svg>
          <select
            aria-label="Ordenar por"
            value={`${filtros.sort}:${filtros.dir}`}
            onChange={(e) => {
              const [sort, dir] = e.target.value.split(':') as [SortKey, Filters['dir']];
              setFiltros((f) => ({ ...f, sort, dir }));
            }}
          >
            {ORDENES.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </span>
      </Buscador>

      <Segmentos label="Filtrar por estado" activa={soloAlertas ? 'alert' : filtros.status}>
        {FILTROS.map((filtro) => (
          <button
            key={filtro.value}
            className="m-chip"
            type="button"
            aria-pressed={!soloAlertas && filtros.status === filtro.value}
            onClick={() => elegir(filtro.value)}
          >
            {filtro.label}
          </button>
        ))}
        <button
          className="m-chip"
          type="button"
          aria-pressed={soloAlertas}
          onClick={() => setParams({ ver: 'alertas' }, { replace: true })}
        >
          Solo alertas
        </button>
      </Segmentos>

      {!ready && <FilasEspera />}
      {ready && !visibles.length && (
        <p className="m-empty" role="status">
          {trucks.length
            ? soloAlertas && !filtros.q
              ? 'Ningún camión está en alerta.'
              : 'Ningún camión coincide con los filtros.'
            : fleetError
              ? 'No se pudo cargar la flota. Reintentando…'
              : 'Todavía no hay camiones en la flota.'}
        </p>
      )}
      {enAlerta.length > 0 && <Grupo titulo="Necesitan atención">{enAlerta.map(fila)}</Grupo>}
      {resto.length > 0 && (
        <Grupo titulo={enAlerta.length ? 'El resto' : undefined}>{resto.map(fila)}</Grupo>
      )}
    </section>
  );
}
