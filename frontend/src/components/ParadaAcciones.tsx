import { useId, useLayoutEffect, useRef, useState, type FormEvent } from 'react';
import type { TripStop } from '../api/types';
import { leerCoordenadas, type Punto } from '../lib/coordenadas';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';
import { DestinationInput } from './DestinationInput';

/*
 * «Ubicar» y «Quitar» de una parada pendiente, y la ventana del pin manual.
 * Las usa `StopTimeline`, que decide qué parada admite cada una.
 */
export function AccionesParada({
  stop,
  ocupado,
  onUbicar,
  onQuitar,
}: {
  stop: TripStop;
  ocupado: boolean;
  onUbicar?: () => void;
  onQuitar?: () => void;
}) {
  return (
    <div className="tl-acciones">
      {onUbicar && (
        <button
          type="button"
          data-ubicar=""
          aria-label={`Ubicar la parada ${stop.seq}`}
          aria-haspopup="dialog"
          aria-disabled={ocupado}
          onClick={() => !ocupado && onUbicar()}
        >
          Ubicar
        </button>
      )}
      {onQuitar && (
        <button
          type="button"
          data-quitar=""
          aria-label={`Quitar la parada ${stop.seq}`}
          aria-haspopup="dialog"
          aria-disabled={ocupado}
          onClick={() => !ocupado && onQuitar()}
        >
          Quitar
        </button>
      )}
    </div>
  );
}

interface UbicarProps {
  stop: TripStop;
  /** En táctil no se enfoca el campo al abrir: el teclado taparía las sugerencias. */
  movil: boolean;
  /** `null` = listo; un texto = no se guardó y se puede reintentar. */
  onGuardar: (stop: TripStop, punto: Punto) => Promise<string | null>;
  onCerrar: () => void;
}

/*
 * `<dialog>` modal, como el cambio de contraseña. El punto sale de una sugerencia
 * o de "lat, lng" pegadas: el campo de coordenadas es el que manda, igual que en
 * `DepotSection`. La dirección de la parada no se cambia.
 */
export function UbicarDialogo({ stop, movil, onGuardar, onCerrar }: UbicarProps) {
  const ventana = useRef<HTMLDialogElement>(null);
  const id = useId();
  const [direccion, setDireccion] = useState(stop.address);
  const [coordenadas, setCoordenadas] = useState('');
  /* Las que vinieron de una sugerencia se descartan si después se cambia la dirección. */
  const deSugerencia = useRef(false);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState('');
  const punto = leerCoordenadas(coordenadas);

  const cerrar = () => {
    if (!guardando) onCerrar();
  };
  useCerrarConAtras(true, cerrar);

  useLayoutEffect(() => {
    const dialogo = ventana.current;
    dialogo?.showModal();
    if (!movil) dialogo?.querySelector<HTMLInputElement>('.dest input')?.focus();
    return () => dialogo?.close();
  }, [movil]);

  const guardar = async (e: FormEvent) => {
    e.preventDefault();
    if (!punto || guardando) return;
    setGuardando(true);
    setError('');
    const fallo = await onGuardar(stop, punto);
    if (fallo === null) {
      onCerrar();
      return;
    }
    setError(fallo);
    setGuardando(false);
  };

  return (
    <dialog
      ref={ventana}
      className="clave-dialogo ubicar-dialogo"
      aria-labelledby={`${id}-t`}
      aria-describedby={`${id}-d`}
      onCancel={(e) => {
        e.preventDefault();
        cerrar();
      }}
      /* El navegador puede cerrarlo sin avisar antes (Esc repetido). */
      onClose={() => {
        if (!ventana.current?.open) onCerrar();
      }}
    >
      <div className="clave-cabecera">
        <h3 id={`${id}-t`}>Ubicar la parada {stop.seq}</h3>
        <button
          type="button"
          className="clave-cerrar"
          aria-label="Cerrar"
          disabled={guardando}
          onClick={cerrar}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </div>
      <p id={`${id}-d`} className="ubicar-direccion">
        {stop.address}
      </p>
      <form className="trip-form" onSubmit={(e) => void guardar(e)}>
        <div className="field">
          <span>Buscar dirección</span>
          <DestinationInput
            value={direccion}
            onChange={setDireccion}
            onPick={(sugerencia) => {
              if (sugerencia) {
                deSugerencia.current = true;
                setCoordenadas(`${sugerencia.lat}, ${sugerencia.lng}`);
              } else if (deSugerencia.current) {
                deSugerencia.current = false;
                setCoordenadas('');
              }
            }}
            etiqueta={`Buscar dirección de la parada ${stop.seq}`}
            obligatorio={false}
          />
        </div>
        <label className="field">
          <span>Coordenadas</span>
          <input
            value={coordenadas}
            onChange={(e) => {
              deSugerencia.current = false;
              setCoordenadas(e.target.value);
            }}
            placeholder="-31.4201, -64.1888"
            aria-invalid={coordenadas.trim() !== '' && !punto}
          />
        </label>
        <span className="hint">
          Elegí una dirección sugerida para completarlas, o pegá "latitud, longitud" desde un mapa.
        </span>
        {error && (
          <p className="clave-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="btn-primary" disabled={!punto || guardando}>
          {guardando ? 'Guardando…' : 'Guardar ubicación'}
        </button>
      </form>
    </dialog>
  );
}
