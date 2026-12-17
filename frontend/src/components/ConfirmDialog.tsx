import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';

/*
 * Ventana de confirmación (`AlertDialog` del design system): bloquea la pantalla
 * hasta que se responde. Se reserva para algo que no se puede deshacer.
 *
 * - Título que dice qué pasa; el texto solo suma contexto.
 * - Botones con verbos («Borrar ruta», no «Aceptar»); la acción destructiva va
 *   en rojo y «Cancelar» siempre está.
 * - El foco arranca en «Cancelar», Esc cancela y el foco queda encerrado.
 * - `role="alertdialog"` y `aria-modal`; al cerrar, el foco vuelve a donde estaba.
 * - Fondo oscurecido y tarjeta de vidrio denso, sin borde.
 */
interface Props {
  abierto: boolean;
  titulo: string;
  children?: ReactNode;
  accion: string;
  onConfirmar: () => void;
  onCancelar: () => void;
  /** Mientras la acción se ejecuta, los botones no responden. */
  ocupado?: boolean;
}

export function ConfirmDialog({
  abierto,
  titulo,
  children,
  accion,
  onConfirmar,
  onCancelar,
  ocupado = false,
}: Props) {
  const tarjeta = useRef<HTMLDivElement>(null);
  const cancelar = useRef<HTMLButtonElement>(null);
  const origen = useRef<HTMLElement | null>(null);
  const id = useId();

  useEffect(() => {
    if (!abierto) return;
    origen.current = document.activeElement as HTMLElement | null;
    cancelar.current?.focus();
    return () => origen.current?.focus();
  }, [abierto]);

  useCerrarConAtras(abierto, () => {
    if (!ocupado) onCancelar();
  });

  if (!abierto) return null;

  const alTeclear = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      if (!ocupado) onCancelar();
      return;
    }
    if (e.key !== 'Tab') return;
    const focales = [...(tarjeta.current?.querySelectorAll<HTMLElement>('button:not([disabled])') ?? [])];
    if (!focales.length) return;
    const primero = focales[0];
    const ultimo = focales[focales.length - 1];
    if (e.shiftKey && document.activeElement === primero) {
      e.preventDefault();
      ultimo.focus();
    } else if (!e.shiftKey && document.activeElement === ultimo) {
      e.preventDefault();
      primero.focus();
    }
  };

  return createPortal(
    <div
      className="dialogo-fondo"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !ocupado) onCancelar();
      }}
    >
      <div
        ref={tarjeta}
        className="dialogo"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={`${id}-t`}
        aria-describedby={children ? `${id}-d` : undefined}
        onKeyDown={alTeclear}
      >
        <h2 id={`${id}-t`} className="dialogo-titulo">
          {titulo}
        </h2>
        {children && (
          <div id={`${id}-d`} className="dialogo-texto">
            {children}
          </div>
        )}
        <div className="dialogo-botones">
          <button
            ref={cancelar}
            type="button"
            className="dialogo-btn dialogo-btn--cancelar"
            disabled={ocupado}
            onClick={onCancelar}
          >
            Cancelar
          </button>
          <button
            type="button"
            className="dialogo-btn dialogo-btn--peligro"
            disabled={ocupado}
            onClick={onConfirmar}
          >
            {accion}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
