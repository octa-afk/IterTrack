import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import { createPortal } from 'react-dom';

/*
 * Selector propio, en lugar del `<select>` nativo: la lista desplegada de un
 * `<select>` la dibuja el sistema operativo y no se puede estilizar. Esta sigue
 * el «Campo con menú» del design system: el campo es el mismo, y el menú es de
 * cristal estándar, de 14 px de radio y con filas de 40 px; la fila activa va
 * en `accent-soft` con el texto en `accent`.
 *
 * El menú se dibuja en un portal (un panel con `backdrop-filter` cortaría su
 * propio desenfoque) y se abre hacia arriba si no entra debajo.
 *
 * Accesible: patrón combobox con lista. El foco se queda en el campo y
 * `aria-activedescendant` indica la opción activa. Flechas, Inicio, Fin, Enter,
 * Espacio y Esc; escribir una letra salta a la opción que empieza con ella.
 */
export interface OpcionSelect {
  value: string;
  label: string;
}

interface Props {
  value: string;
  onChange: (valor: string) => void;
  opciones: OpcionSelect[];
  label: string;
  placeholder?: string;
}

const ALTO_FILA = 40;
const ALTO_MAX = ALTO_FILA * 6 + 12;

export function Select({ value, onChange, opciones, label, placeholder = 'Elegí una opción' }: Props) {
  const [abierto, setAbierto] = useState(false);
  const [activa, setActiva] = useState(0);
  const [pos, setPos] = useState<{ top: number; left: number; width: number } | null>(null);
  const boton = useRef<HTMLButtonElement>(null);
  const lista = useRef<HTMLDivElement>(null);
  const id = useId();

  const colocado = pos !== null;
  const indiceElegido = opciones.findIndex((o) => o.value === value);
  const elegida = indiceElegido >= 0 ? opciones[indiceElegido] : undefined;

  const abrir = () => {
    setActiva(Math.max(indiceElegido, 0));
    setAbierto(true);
  };

  const elegir = (i: number) => {
    const opcion = opciones[i];
    if (opcion) onChange(opcion.value);
    setAbierto(false);
    boton.current?.focus();
  };

  useLayoutEffect(() => {
    if (!abierto) return;
    const colocar = () => {
      const r = boton.current?.getBoundingClientRect();
      if (!r) return;
      const alto = Math.min(ALTO_MAX, opciones.length * ALTO_FILA + 12);
      const abajo = r.bottom + 6;
      const top = abajo + alto > window.innerHeight - 8 ? Math.max(8, r.top - alto - 6) : abajo;
      setPos({ top, left: r.left, width: r.width });
    };
    colocar();
    window.addEventListener('resize', colocar);
    window.addEventListener('scroll', colocar, true);
    return () => {
      window.removeEventListener('resize', colocar);
      window.removeEventListener('scroll', colocar, true);
    };
  }, [abierto, opciones.length]);

  useEffect(() => {
    if (!abierto) return;
    const fuera = (e: MouseEvent) => {
      const t = e.target as Node;
      if (lista.current?.contains(t) || boton.current?.contains(t)) return;
      setAbierto(false);
    };
    document.addEventListener('mousedown', fuera);
    return () => document.removeEventListener('mousedown', fuera);
  }, [abierto]);

  /* La opción activa siempre queda a la vista. */
  useEffect(() => {
    if (!abierto) return;
    document.getElementById(`${id}-op-${activa}`)?.scrollIntoView({ block: 'nearest' });
  }, [abierto, activa, id, colocado]);

  const alTeclear = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (!opciones.length) return;
    if (!abierto) {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) {
        e.preventDefault();
        abrir();
      }
      return;
    }
    switch (e.key) {
      case 'ArrowDown': setActiva((i) => (i + 1) % opciones.length); break;
      case 'ArrowUp': setActiva((i) => (i <= 0 ? opciones.length - 1 : i - 1)); break;
      case 'Home': setActiva(0); break;
      case 'End': setActiva(opciones.length - 1); break;
      case 'Enter':
      case ' ': elegir(activa); break;
      case 'Escape': setAbierto(false); break;
      case 'Tab': setAbierto(false); return;
      default: {
        if (e.key.length !== 1) return;
        const letra = e.key.toLowerCase();
        const siguiente = opciones.findIndex(
          (o, i) => i > activa && o.label.toLowerCase().startsWith(letra),
        );
        const alguna = opciones.findIndex((o) => o.label.toLowerCase().startsWith(letra));
        const destino = siguiente >= 0 ? siguiente : alguna;
        if (destino < 0) return;
        setActiva(destino);
      }
    }
    e.preventDefault();
  };

  return (
    <>
      <button
        ref={boton}
        type="button"
        className="sel-campo"
        role="combobox"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={abierto}
        aria-controls={abierto ? `${id}-lista` : undefined}
        aria-activedescendant={abierto ? `${id}-op-${activa}` : undefined}
        onClick={() => (abierto ? setAbierto(false) : abrir())}
        onKeyDown={alTeclear}
      >
        <span className="sel-valor" data-vacio={elegida ? undefined : true}>
          {elegida?.label ?? placeholder}
        </span>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M6 9.5l6 6 6-6" />
        </svg>
      </button>
      {abierto &&
        createPortal(
          <div
            ref={lista}
            id={`${id}-lista`}
            className="sel-menu"
            role="listbox"
            aria-label={label}
            style={{
              top: pos?.top ?? -9999,
              left: pos?.left ?? -9999,
              width: pos?.width,
              maxHeight: ALTO_MAX,
            }}
          >
            {opciones.map((opcion, i) => (
              <div
                key={opcion.value}
                id={`${id}-op-${i}`}
                role="option"
                aria-selected={opcion.value === value}
                data-activa={i === activa || undefined}
                className="sel-op"
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => setActiva(i)}
                onClick={() => elegir(i)}
              >
                {opcion.label}
              </div>
            ))}
          </div>,
          document.body,
        )}
    </>
  );
}
