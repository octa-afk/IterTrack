import { useState } from 'react';
import type { TripStop } from '../api/types';
import { formatDistance, formatMinutes } from '../lib/trucks';
import { useSeguimientoViaje } from '../state/seguimientoViaje';
import { useNextStop } from '../state/useNextStop';

/*
 * Línea de paradas de un viaje: cada parada se nombra por su dirección, la
 * próxima va resaltada con lo que falta (distancia y tiempo) y las completadas
 * se pliegan en una fila cuando son muchas. La comparten el detalle de unidad
 * de Camiones y el recorrido de un viaje en Rutas.
 *
 * Lo que falta hasta la próxima parada sólo se sabe si el camión tiene ese viaje
 * abierto: por eso recibe el camión (`truck`) y no lo pide si el viaje terminó.
 * Comparte el seguimiento con el mapa, así que no agrega pedidos.
 */

/* Con más paradas que esto, las completadas se pliegan en una sola fila. */
const PARADAS_VISIBLES = 5;

const ESTADO: Record<string, string> = {
  pending: 'Pendiente',
  arrived: 'En el lugar',
  delivered: 'Completada',
};

interface Props {
  stops: TripStop[];
  /** Camión con este viaje abierto, para la distancia y el tiempo a la próxima. */
  truck?: { id: number; lat: number | null; lng: number | null } | null;
  /** En móvil usa el diseño compacto con badges sin alterar el escritorio. */
  movil?: boolean;
}

function abreviarDireccion(direccion: string): string {
  return direccion.replace(/\bAvenida\b/gi, 'Av.');
}

export function StopTimeline({ stops, truck = null, movil = false }: Props) {
  const nextStop = useNextStop(truck?.id ?? null, truck?.lat ?? null, truck?.lng ?? null);
  const seguimiento = useSeguimientoViaje(truck?.id ?? null);
  const [desplegado, setDesplegado] = useState(false);

  const paradas = [...stops].sort((a, b) => a.seq - b.seq);
  const hechas = paradas.filter((s) => s.status === 'delivered').length;
  const proxima =
    nextStop?.state === 'ok'
      ? paradas.find((s) => s.seq === nextStop.stopSeq)
      : paradas.find((s) => s.status !== 'delivered');
  const colapsar = paradas.length > PARADAS_VISIBLES && hechas > 1;
  const visibles = colapsar && !desplegado ? paradas.filter((s) => s.status !== 'delivered') : paradas;

  /* Las paradas llegan antes que la ruta: mientras tanto no es «sin ruta», es que falta. */
  const calculandoRuta =
    !!seguimiento?.viaje &&
    !seguimiento.ruta &&
    !seguimiento.sinRuta &&
    paradas.some((s) => s.status === 'pending' && s.lat !== null && s.lng !== null);

  if (!paradas.length) return null;

  if (movil) {
    return (
      <div className="m-tl">
        <p className="m-label m-tl-head">
          Paradas · {hechas} de {paradas.length}
        </p>
        <ol className="tl-lista m-tl-lista">
          {colapsar && (
            <li data-e="done">
              <span className="tl-mk" aria-hidden="true">
                <Tilde />
              </span>
              <div className="tl-st">
                <button
                  type="button"
                  className="tl-colapsa"
                  aria-expanded={desplegado}
                  onClick={() => setDesplegado((v) => !v)}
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
            const hecha = stop.status === 'delivered';
            const esProxima = !hecha && stop.id === proxima?.id;
            const e = esProxima ? 'next' : hecha ? 'done' : 'todo';
            const estadoTexto = ESTADO[stop.status] ?? 'Pendiente';
            return (
              <li key={stop.id} data-e={e}>
                <span className="tl-mk" aria-hidden="true">
                  {hecha && <Tilde />}
                </span>
                <div className="tl-st">
                  <b className="tl-dir" title={stop.address}>
                    {abreviarDireccion(stop.address)}
                  </b>
                  {stop.receiver && <span className="tl-rec">{stop.receiver}</span>}
                  <div className="m-tl-badges">
                    {esProxima ? (
                      <>
                        <span className="m-tl-badge m-tl-badge--proxima">
                          {nextStop?.state === 'ok'
                            ? `PRÓXIMA · ${formatMinutes(nextStop.durationS)}`
                            : 'PRÓXIMA'}
                        </span>
                        {nextStop?.state === 'ok' && (
                          <span className="m-tl-badge m-tl-badge--gris">
                            {formatDistance(nextStop.distanceM)}
                          </span>
                        )}
                        {stop.status === 'arrived' && (
                          <span className="m-tl-badge m-tl-badge--gris">En el lugar</span>
                        )}
                        {stop.needs_review && (
                          <span className="m-tl-badge m-tl-badge--warn">Sin ubicar</span>
                        )}
                      </>
                    ) : hecha ? (
                      <span className="m-tl-badge m-tl-badge--hecha">Completada</span>
                    ) : (
                      <>
                        <span className="m-tl-badge m-tl-badge--gris">{estadoTexto}</span>
                        {stop.needs_review && (
                          <span className="m-tl-badge m-tl-badge--warn">Sin ubicar</span>
                        )}
                      </>
                    )}
                  </div>
                  {esProxima && (
                    <span className="tl-sub">
                      {truck
                        ? nextStop?.state === 'ok'
                          ? 'En camino'
                          : calculandoRuta
                            ? 'Calculando ruta…'
                            : 'Sin ruta disponible'
                        : estadoTexto}
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      </div>
    );
  }

  return (
    <ol className="tl-lista">
      {colapsar && (
        <li data-e="done">
          <span className="tl-mk" aria-hidden="true">
            <Tilde />
          </span>
          <div className="tl-st">
            <button
              type="button"
              className="tl-colapsa"
              aria-expanded={desplegado}
              onClick={() => setDesplegado((v) => !v)}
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
        const hecha = stop.status === 'delivered';
        const esProxima = !hecha && stop.id === proxima?.id;
        const e = esProxima ? 'next' : hecha ? 'done' : 'todo';
        return (
          <li key={stop.id} data-e={e}>
            <span className="tl-mk" aria-hidden="true">
              {hecha && <Tilde />}
            </span>
            <div className="tl-st">
              {esProxima && (
                <div className="tl-top">
                  <span className="tl-chip">Próxima</span>
                  {nextStop?.state === 'ok' && (
                    <span className="tl-min">{formatMinutes(nextStop.durationS)}</span>
                  )}
                </div>
              )}
              <b className="tl-dir" title={stop.address}>
                {stop.address}
              </b>
              {stop.receiver && <span className="tl-rec">{stop.receiver}</span>}
              {esProxima && truck ? (
                <span className="tl-sub">
                  {nextStop?.state === 'ok'
                    ? `${formatDistance(nextStop.distanceM)} de distancia`
                    : calculandoRuta
                      ? 'Calculando ruta…'
                      : 'Sin ruta disponible'}
                </span>
              ) : (
                <span className="tl-estado">
                  <i aria-hidden="true" />
                  {ESTADO[stop.status] ?? 'Pendiente'}
                </span>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function Tilde() {
  return (
    <svg viewBox="0 0 24 24">
      <path d="M6 12.5l4 4 8-9" />
    </svg>
  );
}
