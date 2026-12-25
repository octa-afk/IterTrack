import { useEffect, useRef, useState } from 'react';
import type { TripStop } from '../api/types';
import type { Punto } from '../lib/coordenadas';
import { formatDistance, formatMinutes } from '../lib/trucks';
import { useSeguimientoViaje } from '../state/seguimientoViaje';
import { useNextStop } from '../state/useNextStop';
import { ConfirmDialog } from './ConfirmDialog';
import { AccionesParada, UbicarDialogo } from './ParadaAcciones';
import { StateIcon } from './StateIcon';

/*
 * Línea de paradas de un viaje: cada parada se nombra por su dirección, la
 * próxima va resaltada con lo que falta (distancia y tiempo) y las completadas
 * se pliegan en una fila cuando son muchas. La comparten el detalle de unidad
 * de Camiones y el recorrido de un viaje en Rutas.
 *
 * Lo que falta hasta la próxima parada sólo se sabe si el camión tiene ese viaje
 * abierto: por eso recibe el camión (`truck`) y no lo pide si el viaje terminó.
 * Comparte el seguimiento con el mapa, así que no agrega pedidos.
 *
 * Con `onMover`, cada parada pendiente suma los botones de subir y bajar; con
 * `onQuitar`, «Quitar» (salvo que sea la única); con `onUbicar`, «Ubicar» en las
 * que no tienen coordenada.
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
  /** Si se pasa, las paradas pendientes se pueden subir (-1) y bajar (1). */
  onMover?: (stopId: number, paso: -1 | 1) => void;
  /** Se confirma antes de llamarlo. */
  onQuitar?: (stop: TripStop) => Promise<void>;
  /** `null` = listo; un texto = no se guardó y se puede reintentar. */
  onUbicar?: (stop: TripStop, punto: Punto) => Promise<string | null>;
  /** Se está guardando un cambio de paradas: los botones no responden. */
  moviendo?: boolean;
}

/** Sin coordenada el destino no sale en el mapa ni se marca solo como entregado. */
function sinUbicar(stop: TripStop): boolean {
  return stop.lat === null || stop.lng === null || stop.needs_review;
}

function abreviarDireccion(direccion: string): string {
  return direccion.replace(/\bAvenida\b/gi, 'Av.');
}

export function StopTimeline({
  stops,
  truck = null,
  movil = false,
  onMover,
  onQuitar,
  onUbicar,
  moviendo = false,
}: Props) {
  const nextStop = useNextStop(truck?.id ?? null, truck?.lat ?? null, truck?.lng ?? null);
  const seguimiento = useSeguimientoViaje(truck?.id ?? null);
  const [desplegado, setDesplegado] = useState(false);
  const [aQuitar, setAQuitar] = useState<TripStop | null>(null);
  const [quitando, setQuitando] = useState(false);
  const [aUbicar, setAUbicar] = useState<TripStop | null>(null);
  const contenedor = useRef<HTMLElement | null>(null);
  const guardarContenedor = (el: HTMLElement | null) => {
    contenedor.current = el;
  };
  /* A dónde va el foco al cerrar una ventana: el botón que la abrió puede no existir más. */
  const focoPendiente = useRef<{ stopId?: number; indice: number; boton: string } | null>(null);

  const paradas = [...stops].sort((a, b) => a.seq - b.seq);
  const hechas = paradas.filter((s) => s.status === 'delivered').length;
  /* La ruta puede haber quedado vieja (reordenaron o ya se entregó): sólo vale si su
     parada sigue en el mismo lugar. */
  const enRuta =
    nextStop?.state === 'ok'
      ? paradas.find(
          (s) => s.id === nextStop.stopId && s.seq === nextStop.stopSeq && s.status !== 'delivered',
        )
      : undefined;
  const tramo = nextStop?.state === 'ok' && enRuta ? nextStop : null;
  const proxima = enRuta ?? paradas.find((s) => s.status !== 'delivered');
  const pendientes = paradas.filter((s) => s.status === 'pending').map((s) => s.id);
  const botones = (stop: TripStop) =>
    onMover && stop.status === 'pending' ? (
      <Mover
        stop={stop}
        primera={stop.id === pendientes[0]}
        ultima={stop.id === pendientes[pendientes.length - 1]}
        moviendo={moviendo}
        onMover={onMover}
      />
    ) : null;
  const acciones = (stop: TripStop) => {
    if (stop.status !== 'pending') return null;
    const quitar = onQuitar && paradas.length > 1 ? () => setAQuitar(stop) : undefined;
    const ubicar = onUbicar && sinUbicar(stop) ? () => setAUbicar(stop) : undefined;
    return quitar || ubicar ? (
      <AccionesParada stop={stop} ocupado={moviendo} onQuitar={quitar} onUbicar={ubicar} />
    ) : null;
  };

  useEffect(() => {
    const foco = focoPendiente.current;
    if (!foco || aQuitar || aUbicar) return;
    focoPendiente.current = null;
    const id = foco.stopId ?? pendientes[Math.min(foco.indice, pendientes.length - 1)];
    const fila = contenedor.current?.querySelector(`[data-parada="${id}"]`);
    const boton =
      fila?.querySelector<HTMLElement>(foco.boton) ??
      fila?.querySelector<HTMLElement>('button:not([aria-disabled="true"])');
    (boton ?? contenedor.current)?.focus();
  });

  const confirmarQuitar = async () => {
    if (!aQuitar || !onQuitar || quitando) return;
    const indice = Math.max(0, pendientes.indexOf(aQuitar.id));
    setQuitando(true);
    await onQuitar(aQuitar);
    setQuitando(false);
    focoPendiente.current = { indice, boton: '[data-quitar]' };
    setAQuitar(null);
  };

  const cerrarUbicar = () => {
    if (aUbicar) focoPendiente.current = { stopId: aUbicar.id, indice: 0, boton: '[data-ubicar]' };
    setAUbicar(null);
  };

  const ventanas = (
    <>
      <ConfirmDialog
        abierto={aQuitar !== null}
        titulo="¿Quitar esta parada?"
        accion="Quitar parada"
        ocupado={quitando}
        onCancelar={() => setAQuitar(null)}
        onConfirmar={() => void confirmarQuitar()}
      >
        {aQuitar && (
          <>
            Se quita del viaje la parada {aQuitar.seq}: <b>{aQuitar.address}</b>. No se puede
            deshacer.
          </>
        )}
      </ConfirmDialog>
      {aUbicar && onUbicar && (
        <UbicarDialogo stop={aUbicar} movil={movil} onGuardar={onUbicar} onCerrar={cerrarUbicar} />
      )}
    </>
  );

  const colapsar = paradas.length > PARADAS_VISIBLES && hechas > 1;
  const visibles = colapsar && !desplegado ? paradas.filter((s) => s.status !== 'delivered') : paradas;

  /* Las paradas llegan antes que la ruta: mientras tanto no es «sin ruta», es que falta. */
  const calculandoRuta =
    !!seguimiento?.viaje &&
    (!seguimiento.ruta || (nextStop?.state === 'ok' && !enRuta)) &&
    !seguimiento.sinRuta &&
    paradas.some((s) => s.status === 'pending' && s.lat !== null && s.lng !== null);

  if (!paradas.length) return null;

  if (movil) {
    return (
      <div className="m-tl" ref={guardarContenedor} tabIndex={-1}>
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
            const mover = botones(stop);
            return (
              <li
                key={stop.id}
                data-e={e}
                data-parada={stop.id}
                className={mover ? 'tl-movible' : undefined}
              >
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
                          {tramo ? `PRÓXIMA · ${formatMinutes(tramo.durationS)}` : 'PRÓXIMA'}
                        </span>
                        {tramo && (
                          <span className="m-tl-badge m-tl-badge--gris">
                            {formatDistance(tramo.distanceM)}
                          </span>
                        )}
                        {stop.status === 'arrived' && (
                          <span className="m-tl-badge m-tl-badge--gris">En el lugar</span>
                        )}
                        {sinUbicar(stop) && (
                          <span className="m-tl-badge m-tl-badge--warn">Sin ubicar</span>
                        )}
                      </>
                    ) : hecha ? (
                      <span className="m-tl-badge m-tl-badge--hecha">Completada</span>
                    ) : (
                      <>
                        <span className="m-tl-badge m-tl-badge--gris">{estadoTexto}</span>
                        {sinUbicar(stop) && (
                          <span className="m-tl-badge m-tl-badge--warn">Sin ubicar</span>
                        )}
                      </>
                    )}
                  </div>
                  {esProxima && (
                    <span className="tl-sub">
                      {truck
                        ? tramo
                          ? 'En camino'
                          : calculandoRuta
                            ? 'Calculando ruta…'
                            : 'Sin ruta disponible'
                        : estadoTexto}
                    </span>
                  )}
                  {acciones(stop)}
                </div>
                {mover}
              </li>
            );
          })}
        </ol>
        {ventanas}
      </div>
    );
  }

  return (
    <>
      <ol className="tl-lista" ref={guardarContenedor} tabIndex={-1}>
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
          const mover = botones(stop);
          return (
            <li
              key={stop.id}
              data-e={e}
              data-parada={stop.id}
              className={mover ? 'tl-movible' : undefined}
            >
              <span className="tl-mk" aria-hidden="true">
                {hecha && <Tilde />}
              </span>
              <div className="tl-st">
                {esProxima && (
                  <div className="tl-top">
                    <span className="tl-chip">Próxima</span>
                    {tramo && <span className="tl-min">{formatMinutes(tramo.durationS)}</span>}
                  </div>
                )}
                <b className="tl-dir" title={stop.address}>
                  {stop.address}
                </b>
                {stop.receiver && <span className="tl-rec">{stop.receiver}</span>}
                {esProxima && truck ? (
                  <span className="tl-sub">
                    {tramo
                      ? `${formatDistance(tramo.distanceM)} de distancia`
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
                {!hecha && sinUbicar(stop) && (
                  <span className="tl-sinubicar">
                    <StateIcon kind="alert" />
                    Sin ubicar
                  </span>
                )}
                {acciones(stop)}
              </div>
              {mover}
            </li>
          );
        })}
      </ol>
      {ventanas}
    </>
  );
}

/*
 * Usan `aria-disabled` y no `disabled`: un botón deshabilitado pierde el foco, y
 * con teclado hay que poder seguir moviendo la misma parada.
 */
function Mover({
  stop,
  primera,
  ultima,
  moviendo,
  onMover,
}: {
  stop: TripStop;
  primera: boolean;
  ultima: boolean;
  moviendo: boolean;
  onMover: (stopId: number, paso: -1 | 1) => void;
}) {
  const sinSubir = moviendo || primera;
  const sinBajar = moviendo || ultima;
  return (
    <div className="tl-mover">
      <button
        type="button"
        aria-label={`Subir la parada ${stop.seq}`}
        title="Subir"
        aria-disabled={sinSubir}
        onClick={() => !sinSubir && onMover(stop.id, -1)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M6 14.5l6-6 6 6" />
        </svg>
      </button>
      <button
        type="button"
        aria-label={`Bajar la parada ${stop.seq}`}
        title="Bajar"
        aria-disabled={sinBajar}
        onClick={() => !sinBajar && onMover(stop.id, 1)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M6 9.5l6 6 6-6" />
        </svg>
      </button>
    </div>
  );
}

function Tilde() {
  return (
    <svg viewBox="0 0 24 24">
      <path d="M6 12.5l4 4 8-9" />
    </svg>
  );
}
