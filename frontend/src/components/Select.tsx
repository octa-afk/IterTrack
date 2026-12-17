import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import { createPortal } from 'react-dom';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';

/*
 * Selector propio, en lugar del `<select>` nativo: la lista desplegada de un
 * `<select>` la dibuja el sistema operativo y no se puede estilizar. Esta sigue
 * el «Campo con menú» del design system: el campo es el mismo, y el menú es de
 * cristal estándar, de 14 px de radio y con filas de 40 px; la fila activa va
 * en `accent-soft` con el texto en `accent`.
 *
 * El menú se dibuja en un portal (un panel con `backdrop-filter` cortaría su
 * propio desenfoque). En táctil se abre SIEMPRE debajo del campo: si no entra,
 * desplaza la pantalla (agregando espacio al final si hace falta) y recorta su
 * alto. Con mouse se abre hacia arriba si no entra debajo.
 *
 * Accesible: patrón combobox con lista. El foco se queda en el campo y
 * `aria-activedescendant` indica la opción activa. Flechas, Inicio, Fin, Enter,
 * Espacio y Esc; escribir una letra salta a la opción que empieza con ella.
 *
 * Con `buscar`, la lista trae un campo para filtrar escribiendo (patentes,
 * dadores). Con mouse el foco entra al campo; en táctil queda en la lista, así
 * el teclado no se abre solo.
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
  buscar?: boolean;
}

/* En pantallas táctiles la fila mide 44 px (ver `mobile.css`). */
const esTactil = () => window.matchMedia('(hover: none) and (pointer: coarse)').matches;
const altoFila = () => (esTactil() ? 44 : 40);

/* El contenedor que desplaza al campo, aunque hoy no tenga de más. */
function contenedorDesplazable(nodo: HTMLElement): HTMLElement | null {
  for (let e = nodo.parentElement; e; e = e.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(e).overflowY)) return e;
  }
  return null;
}

/* Sin acentos, espacios ni mayúsculas: «ab 123» encuentra «AB123». */
const normalizar = (texto: string) =>
  texto
    .normalize('NFD')
    .replace(/[\u0300-\u036f\s-]/g, '')
    .toLowerCase();

export function Select({
  value,
  onChange,
  opciones: todas,
  label,
  placeholder = 'Elegí una opción',
  buscar = false,
}: Props) {
  const [abierto, setAbierto] = useState(false);
  const [activa, setActiva] = useState(0);
  const [pos, setPos] = useState<{ top: number; left: number; width: number; alto: number } | null>(
    null,
  );
  const [texto, setTexto] = useState('');
  const campo = useRef<HTMLInputElement>(null);
  const caja = useRef<HTMLDivElement>(null);
  const boton = useRef<HTMLButtonElement>(null);
  const lista = useRef<HTMLDivElement>(null);
  const id = useId();

  const colocado = pos !== null;
  const elegida = todas.find((o) => o.value === value);
  // La opción sin valor («Todos los camiones», «Sin asignar») no se filtra.
  const filtro = buscar ? normalizar(texto) : '';
  const coincide = (o: OpcionSelect) => normalizar(o.label).includes(filtro);
  const opciones = filtro ? todas.filter((o) => o.value === '' || coincide(o)) : todas;
  const sinResultados = Boolean(filtro) && !opciones.some((o) => o.value !== '');

  useCerrarConAtras(abierto, () => setAbierto(false));

  const abrir = () => {
    setTexto('');
    setActiva(Math.max(todas.findIndex((o) => o.value === value), 0));
    setAbierto(true);
  };

  const elegir = (i: number) => {
    const opcion = opciones[i];
    if (opcion) onChange(opcion.value);
    setAbierto(false);
    boton.current?.focus();
  };

  const filtrar = (nuevo: string) => {
    setTexto(nuevo);
    const q = normalizar(nuevo);
    const visibles = todas.filter((o) => o.value === '' || normalizar(o.label).includes(q));
    const primera = visibles.findIndex((o) => o.value !== '' && q);
    setActiva(Math.max(primera, 0));
  };

  useLayoutEffect(() => {
    if (!abierto) return;
    const contenedor = boton.current ? contenedorDesplazable(boton.current) : null;
    const relleno = contenedor?.style.paddingBottom ?? '';
    const colocar = () => {
      const campoCerrado = boton.current;
      if (!campoCerrado) return;
      let r = campoCerrado.getBoundingClientRect();
      const fila = altoFila();
      const extra = 12 + (buscar ? 52 : 0);
      const ideal = Math.min(6, todas.length) * fila + extra;
      const visible = window.visualViewport?.height ?? window.innerHeight;
      if (esTactil()) {
        // Sube la pantalla hasta que entre, sin meter el campo bajo la barra superior.
        const delta = Math.min(r.bottom + 6 + ideal - (visible - 8), r.top - 96);
        if (contenedor && delta > 1) {
          const resto = contenedor.scrollHeight - contenedor.clientHeight - contenedor.scrollTop;
          if (delta > resto) {
            const actual = parseFloat(getComputedStyle(contenedor).paddingBottom);
            contenedor.style.paddingBottom = `${actual + delta - resto}px`;
          }
          contenedor.scrollTop += delta;
          r = campoCerrado.getBoundingClientRect();
        }
        const alto = Math.max(fila + extra, Math.min(ideal, visible - 8 - (r.bottom + 6)));
        setPos({ top: r.bottom + 6, left: r.left, width: r.width, alto });
        return;
      }
      const tope = fila * 6 + 12 + (buscar ? 52 : 0);
      const abajo = r.bottom + 6;
      const top = abajo + ideal > window.innerHeight - 8 ? Math.max(8, r.top - ideal - 6) : abajo;
      setPos({ top, left: r.left, width: r.width, alto: tope });
    };
    colocar();
    window.addEventListener('resize', colocar);
    window.addEventListener('scroll', colocar, true);
    window.visualViewport?.addEventListener('resize', colocar);
    return () => {
      window.visualViewport?.removeEventListener('resize', colocar);
      window.removeEventListener('resize', colocar);
      window.removeEventListener('scroll', colocar, true);
      if (contenedor) contenedor.style.paddingBottom = relleno;
    };
  }, [abierto, buscar, todas.length]);

  useEffect(() => {
    if (!abierto) return;
    const fuera = (e: MouseEvent) => {
      const t = e.target as Node;
      if (caja.current?.contains(t) || boton.current?.contains(t)) return;
      setAbierto(false);
    };
    document.addEventListener('mousedown', fuera);
    return () => document.removeEventListener('mousedown', fuera);
  }, [abierto]);

  useEffect(() => {
    if (!abierto || !buscar || !colocado) return;
    (esTactil() ? lista : campo).current?.focus({ preventScroll: true });
  }, [abierto, buscar, colocado]);

  /* La opción activa siempre queda a la vista. */
  useEffect(() => {
    if (!abierto) return;
    document.getElementById(`${id}-op-${activa}`)?.scrollIntoView({ block: 'nearest' });
  }, [abierto, activa, id, colocado]);

  const alTeclear = (e: KeyboardEvent<HTMLElement>) => {
    if (abierto && buscar) {
      // El foco está en el panel: salir lo devuelve al campo que lo abrió.
      if (e.key === 'Escape' || e.key === 'Tab') {
        if (e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
        }
        setAbierto(false);
        boton.current?.focus();
        return;
      }
      // Escribiendo, el espacio, Inicio, Fin y las letras son del campo.
      const enCampo = e.target === campo.current;
      if (enCampo && !['ArrowDown', 'ArrowUp', 'Enter'].includes(e.key)) return;
    }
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
        role={buscar ? undefined : 'combobox'}
        aria-label={buscar ? `${label}: ${elegida?.label ?? placeholder}` : label}
        aria-haspopup="listbox"
        aria-expanded={abierto}
        aria-controls={abierto ? `${id}-lista` : undefined}
        aria-activedescendant={abierto && !buscar ? `${id}-op-${activa}` : undefined}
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
            ref={caja}
            className={buscar ? 'sel-menu sel-menu--buscar' : 'sel-menu'}
            style={{
              top: pos?.top ?? -9999,
              left: pos?.left ?? -9999,
              width: pos?.width,
              maxHeight: pos?.alto,
            }}
          >
            {buscar && (
              <input
                ref={campo}
                className="sel-buscar"
                type="text"
                role="combobox"
                aria-label={`Buscar en ${label.toLowerCase()}`}
                aria-expanded="true"
                aria-autocomplete="list"
                aria-controls={`${id}-lista`}
                aria-activedescendant={opciones.length ? `${id}-op-${activa}` : undefined}
                placeholder="Escribí para buscar"
                autoComplete="off"
                autoCorrect="off"
                spellCheck={false}
                enterKeyHint="done"
                value={texto}
                onChange={(e) => filtrar(e.target.value)}
                onKeyDown={alTeclear}
              />
            )}
            <div
              ref={lista}
              id={`${id}-lista`}
              className="sel-lista"
              role="listbox"
              aria-label={label}
              tabIndex={buscar ? -1 : undefined}
              aria-activedescendant={
                buscar && opciones.length ? `${id}-op-${activa}` : undefined
              }
              onKeyDown={buscar ? alTeclear : undefined}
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
            </div>
            {sinResultados && (
              <p className="sel-nada" role="status">
                Sin resultados
              </p>
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
