import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import { createPortal } from 'react-dom';
import { campoALaVista, esTactil } from '../lib/anclaje';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';

/*
 * Menú de tres puntos (⋮) para las acciones de una fila. El panel se dibuja en
 * un portal al final del <body>: la tabla de viajes tiene scroll propio y un
 * menú adentro quedaría recortado.
 *
 * Accesible: el botón abre un `role="menu"`; flechas, Inicio y Fin recorren las
 * opciones, Enter elige y Esc cierra devolviendo el foco al botón.
 */
export interface OpcionMenu {
  etiqueta: string;
  onElegir: () => void;
  /** Acción destructiva: se pinta en rojo apagado. */
  peligro?: boolean;
  deshabilitada?: boolean;
}

interface Props {
  opciones: OpcionMenu[];
  /** Nombre accesible del botón, p. ej. «Más opciones del viaje 5». */
  etiqueta: string;
}

const ANCHO = 190;

export function RowMenu({ opciones, etiqueta }: Props) {
  const [abierto, setAbierto] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const boton = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();

  const cerrar = (devolverFoco = true) => {
    setAbierto(false);
    if (devolverFoco) boton.current?.focus();
  };

  useCerrarConAtras(abierto, () => cerrar());

  /* Debajo del botón y alineado a su derecha; si no entra abajo, se abre hacia arriba. */
  useLayoutEffect(() => {
    if (!abierto) return;
    const colocar = () => {
      const r = boton.current?.getBoundingClientRect();
      if (!r) return;
      const alto = panel.current?.offsetHeight ?? 90;
      const abajo = r.bottom + 6;
      const top = abajo + alto > window.innerHeight - 8 ? Math.max(8, r.top - alto - 6) : abajo;
      setPos({ top, left: Math.max(8, Math.min(r.right - ANCHO, window.innerWidth - ANCHO - 8)) });
    };
    const desplazar = (e: Event) => {
      if (panel.current?.contains(e.target as Node)) return;
      // En táctil, sin el campo a la vista el panel quedaría suelto.
      if (esTactil() && boton.current && !campoALaVista(boton.current)) setAbierto(false);
      else colocar();
    };
    colocar();
    window.addEventListener('resize', colocar);
    window.addEventListener('scroll', desplazar, true);
    window.visualViewport?.addEventListener('scroll', desplazar);
    return () => {
      window.visualViewport?.removeEventListener('scroll', desplazar);
      window.removeEventListener('resize', colocar);
      window.removeEventListener('scroll', desplazar, true);
    };
  }, [abierto]);

  useEffect(() => {
    if (!abierto) return;
    const fuera = (e: MouseEvent) => {
      const t = e.target as Node;
      if (panel.current?.contains(t) || boton.current?.contains(t)) return;
      setAbierto(false);
    };
    document.addEventListener('mousedown', fuera);
    return () => document.removeEventListener('mousedown', fuera);
  }, [abierto]);

  useEffect(() => {
    if (abierto && pos) {
      panel.current?.querySelector<HTMLElement>('[role="menuitem"]:not([disabled])')?.focus();
    }
    // Solo al abrir: mover el foco en cada reposicionamiento molestaría.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [abierto, pos === null]);

  const alTeclear = (e: KeyboardEvent<HTMLDivElement>) => {
    const items = [
      ...(panel.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])') ?? []),
    ];
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === 'Escape') {
      e.preventDefault();
      cerrar();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      items[(i + 1) % items.length]?.focus();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      items[(i <= 0 ? items.length : i) - 1]?.focus();
    } else if (e.key === 'Home') {
      e.preventDefault();
      items[0]?.focus();
    } else if (e.key === 'End') {
      e.preventDefault();
      items[items.length - 1]?.focus();
    } else if (e.key === 'Tab') {
      setAbierto(false);
    }
  };

  // Sin acciones posibles (p. ej. un miembro, en un viaje sin camión) no hay menú.
  if (!opciones.length) return null;

  return (
    <>
      <button
        ref={boton}
        type="button"
        className="row-menu-btn"
        aria-haspopup="menu"
        aria-expanded={abierto}
        aria-controls={abierto ? `${id}-menu` : undefined}
        aria-label={etiqueta}
        title="Más opciones"
        onClick={() => setAbierto((a) => !a)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="5" r="1.9" />
          <circle cx="12" cy="12" r="1.9" />
          <circle cx="12" cy="19" r="1.9" />
        </svg>
      </button>
      {abierto &&
        createPortal(
          <div
            ref={panel}
            id={`${id}-menu`}
            className="row-menu"
            role="menu"
            aria-label={etiqueta}
            style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999, width: ANCHO }}
            onKeyDown={alTeclear}
          >
            {opciones.map((opcion) => (
              <button
                key={opcion.etiqueta}
                type="button"
                role="menuitem"
                className={opcion.peligro ? 'row-menu-item row-menu-item--peligro' : 'row-menu-item'}
                disabled={opcion.deshabilitada}
                onClick={() => {
                  setAbierto(false);
                  // El foco vuelve al botón antes de actuar: si la acción abre
                  // una ventana, es ahí adonde regresa al cerrarla.
                  boton.current?.focus();
                  opcion.onElegir();
                }}
              >
                {opcion.etiqueta}
              </button>
            ))}
          </div>,
          document.body,
        )}
    </>
  );
}
