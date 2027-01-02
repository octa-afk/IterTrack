import { useEffect, useState } from 'react';
import { STATUS, ago, type SortKey, type TruckStatus } from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import { FleetSearch } from './FleetSearch';
import { Pildoras } from './Pildoras';
import { StateIcon } from './StateIcon';

/*
 * El panel se recuerda comprimido entre visitas: quien mira el mapa con el
 * buscador a mano no quiere desplegar la flota en cada carga.
 */
const COLLAPSED_KEY = 'itertrack-fleet-collapsed';

const SEG_OPTIONS = [
  { value: 'all', label: 'Toda la flota' },
  { value: 'alert', label: 'Solo alertas' },
] as const;

const CHIP_OPTIONS = [
  { value: 'all', label: 'Todos' },
  { value: 'move', label: 'Movimiento' },
  { value: 'idle', label: 'Detenidos' },
  { value: 'stop', label: 'Apagados' },
] as const;

const SORT_OPTIONS: { value: SortKey; label: string }[] = [
  { value: 'plate', label: 'Patente' },
  { value: 'speed', label: 'Velocidad' },
  { value: 'fuel', label: 'Combustible' },
  { value: 'updated', label: 'Última señal' },
  { value: 'driver', label: 'Chofer' },
];

export function FleetList() {
  const { trucks, visibleTrucks, selectedId, filters, select, setFilter, ready } = useDashboard();
  const [comprimido, setComprimido] = useState(
    () => localStorage.getItem(COLLAPSED_KEY) === '1',
  );

  useEffect(() => {
    try {
      localStorage.setItem(COLLAPSED_KEY, comprimido ? '1' : '0');
    } catch {
      /* localStorage no disponible: queda sólo el estado en memoria */
    }
  }, [comprimido]);

  return (
    <div className={`card listcard${comprimido ? ' is-collapsed' : ''}`}>
      {/*
       * Cabecera fija del panel: buscador y botón de comprimir. Comprimido deja
       * sólo esta fila; al desplegar, el cuerpo crece hacia abajo desde acá
       * porque el panel está anclado arriba.
       */}
      <div className="hoja-h">
        <h3>Mapa en vivo</h3>
        <span className="hoja-cuenta" id="count">
          {ready ? `${visibleTrucks.length} de ${trucks.length} camiones` : 'Cargando…'}
        </span>
      </div>
      <div className="fleet-head">
        <FleetSearch valor={filters.q} onCambiar={(q) => setFilter({ q })} />
        <button
          className="fleet-collapse"
          type="button"
          aria-expanded={!comprimido}
          aria-controls="fleet-body"
          aria-label={comprimido ? 'Desplegar la flota' : 'Comprimir la flota'}
          title={comprimido ? 'Desplegar la flota' : 'Comprimir la flota'}
          onClick={() => setComprimido((valor) => !valor)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 15l6-6 6 6" />
          </svg>
        </button>
      </div>

      <div className="listcard-body" id="fleet-body" hidden={comprimido}>
      <Pildoras
        etiqueta="Ver"
        clase="pildoras--ancho"
        opciones={SEG_OPTIONS}
        valor={filters.view}
        onElegir={(view) => setFilter({ view })}
      />

      <Pildoras
        etiqueta="Filtrar por estado"
        clase="pildoras--ancho pildoras--chico"
        opciones={CHIP_OPTIONS}
        valor={filters.status}
        onElegir={(status) => setFilter({ status: status as 'all' | TruckStatus })}
      />

      <div className="sorts">
        <select
          id="sort"
          aria-label="Ordenar por"
          value={filters.sort}
          onChange={(e) => setFilter({ sort: e.target.value as SortKey })}
        >
          {SORT_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
        <button
          id="dir"
          type="button"
          className="fleet-collapse orden-dir"
          data-dir={filters.dir}
          aria-label={filters.dir === 'asc' ? 'Orden ascendente' : 'Orden descendente'}
          title={filters.dir === 'asc' ? 'Orden ascendente' : 'Orden descendente'}
          onClick={() => setFilter({ dir: filters.dir === 'asc' ? 'desc' : 'asc' })}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M12 19V5M6 11l6-6 6 6" />
          </svg>
        </button>
      </div>

      <ul id="list">
        {!ready &&
          [0, 1, 2].map((i) => (
            <li key={`carga-${i}`} className="hueso hueso--tarjeta" aria-hidden="true" />
          ))}
        {ready && !visibleTrucks.length && (
          <li className="empty">{trucks.length ? 'Ningún camión coincide con los filtros.' : 'Todavía no hay camiones en la flota.'}</li>
        )}
        {visibleTrucks.map((truck) => (
          <li key={truck.id} className={truck.id === selectedId ? 'sel' : undefined}>
            <button type="button" onClick={() => select(truck.id)}>
              <StateIcon kind={truck.active ? truck.status : 'stop'} />
              <span className="nm">
                {truck.plate}
                {!truck.active && <span className="badge-off">Inactivo</span>}
              </span>
              <span className="sp">
                {truck.active && truck.status !== 'stop' ? truck.speed : '—'}
                <small> km/h</small>
              </span>
              <span className="sb">
                {[
                  truck.active ? STATUS[truck.status].label : 'Apagado',
                  truck.updated ? ago(truck.updated) : 'Sin señal',
                ].join(' · ')}
              </span>
            </button>
          </li>
        ))}
      </ul>
      </div>
    </div>
  );
}
