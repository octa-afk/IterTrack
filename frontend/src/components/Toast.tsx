import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { StateIcon } from './StateIcon';

/*
 * Aviso flotante: aparece arriba, centrado y por encima de todo, y se va solo.
 * Se dibuja en un portal al final del <body> para que ningún panel lo recorte
 * ni lo tape. Un clic lo cierra antes. El éxito se anuncia con `role="status"`
 * y el error con `role="alert"`, para que los lectores de pantalla lo lean.
 *
 * Cambia `mensaje` para mostrar otro aviso: el tiempo se reinicia.
 */
const DURACION_MS = { ok: 4000, error: 7000 } as const;
const SALIDA_MS = 220;

interface Props {
  kind: 'ok' | 'error';
  /** Texto a mostrar; vacío = sin aviso. */
  mensaje: string;
  onCerrar: () => void;
  /** Milisegundos a la vista; por defecto, según el tipo. */
  duracion?: number;
  accion?: { etiqueta: string; onElegir: () => void };
}

export function Toast({ kind, mensaje, onCerrar, duracion = DURACION_MS[kind], accion }: Props) {
  const [saliendo, setSaliendo] = useState(false);
  // `onCerrar` suele ser una función nueva en cada render: si fuera dependencia
  // del efecto, cualquier cambio de la página reiniciaría el tiempo del aviso.
  const cerrar = useRef(onCerrar);
  useEffect(() => {
    cerrar.current = onCerrar;
  });

  useEffect(() => {
    if (!mensaje) return;
    let retiro: number | undefined;
    const espera = window.setTimeout(() => {
      setSaliendo(true);
      retiro = window.setTimeout(() => cerrar.current(), SALIDA_MS);
    }, duracion);
    return () => {
      window.clearTimeout(espera);
      window.clearTimeout(retiro);
      setSaliendo(false);
    };
  }, [mensaje, duracion]);

  if (!mensaje) return null;

  return createPortal(
    <div className="toast-zona">
      <div
        className={`toast${saliendo ? ' toast--sale' : ''}`}
        role={kind === 'error' ? 'alert' : 'status'}
        onClick={() => cerrar.current()}
        title="Cerrar"
      >
        <StateIcon kind={kind === 'error' ? 'alert' : 'ok'} />
        <span>{mensaje}</span>
        {accion && (
          <button
            type="button"
            className="toast-accion"
            onClick={(e) => {
              e.stopPropagation();
              accion.onElegir();
            }}
          >
            {accion.etiqueta}
          </button>
        )}
      </div>
    </div>,
    document.body,
  );
}
