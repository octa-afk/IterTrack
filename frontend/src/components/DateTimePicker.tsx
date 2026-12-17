import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react';
import { createPortal } from 'react-dom';
import { campoALaVista, esTactil } from '../lib/anclaje';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';

/*
 * Selector de fecha y hora del design system de producto (`DateTimePicker`).
 * Reemplaza al `<input type="datetime-local">`, que se ve distinto en cada
 * navegador y no usa nuestros colores.
 *
 * - El campo es un botón con el valor en texto («18 dic 2026, 17:00»).
 * - El panel (calendario a la izquierda, hora a la derecha) se dibuja en un
 *   portal al final del `body`: dentro de un panel de cristal el
 *   `backdrop-filter` del padre cortaría el desenfoque del propio panel.
 * - Semana desde el lunes, hora en 24 h, minutos de 5 en 5. Con `min`, los días
 *   anteriores quedan deshabilitados.
 * - Nada se guarda hasta «Aceptar»; Esc o «Cancelar» devuelven el valor previo.
 * - El valor es ISO local (`YYYY-MM-DDTHH:mm`), el mismo que entregaba el input
 *   nativo, así que quien lo usa no cambia.
 */
const MES = [
  'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
  'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
];
const MES_CORTO = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
const DIAS = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
const HORAS = Array.from({ length: 24 }, (_, h) => h);
const MINUTOS = Array.from({ length: 12 }, (_, i) => i * 5);

interface Fecha {
  y: number;
  mo: number;
  d: number;
  h: number;
  mi: number;
}

const p2 = (n: number) => String(n).padStart(2, '0');

function analizar(valor: string): Fecha | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(valor);
  if (!m) return null;
  return { y: +m[1], mo: +m[2] - 1, d: +m[3], h: +m[4], mi: +m[5] };
}

function serializar(f: Fecha): string {
  return `${f.y}-${p2(f.mo + 1)}-${p2(f.d)}T${p2(f.h)}:${p2(f.mi)}`;
}

function texto(f: Fecha): string {
  return `${f.d} ${MES_CORTO[f.mo]} ${f.y}, ${p2(f.h)}:${p2(f.mi)}`;
}

const soloDia = (f: { y: number; mo: number; d: number }) => new Date(f.y, f.mo, f.d).getTime();

function desdeDate(d: Date, h = 0, mi = 0): Fecha {
  return { y: d.getFullYear(), mo: d.getMonth(), d: d.getDate(), h, mi };
}

interface Props {
  value: string;
  onChange: (valor: string) => void;
  /** Valor mínimo (ISO local); los días anteriores se deshabilitan. */
  min?: string;
  label: string;
  required?: boolean;
  invalid?: boolean;
}

export function DateTimePicker({ value, onChange, min, label, required, invalid }: Props) {
  const actual = analizar(value);
  const [abierto, setAbierto] = useState(false);
  const [borrador, setBorrador] = useState<Fecha | null>(null);
  const [mes, setMes] = useState<{ y: number; mo: number }>(() => {
    const base = actual ?? desdeDate(new Date());
    return { y: base.y, mo: base.mo };
  });
  const [pos, setPos] = useState<{ top: number; left?: number; right?: number } | null>(null);
  const [diaFoco, setDiaFoco] = useState<number | null>(null);

  const campo = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();

  const [hoy] = useState(() => desdeDate(new Date()));
  const minimo = min ? analizar(min) : null;
  const primerDia = minimo ? soloDia(minimo) : null;
  const elegido = borrador ?? actual;

  const abrir = () => {
    const base = actual ?? { ...hoy, h: 9, mi: 0 };
    setBorrador({ ...base, mi: Math.round(base.mi / 5) * 5 === 60 ? 55 : Math.round(base.mi / 5) * 5 });
    setMes({ y: base.y, mo: base.mo });
    setDiaFoco(soloDia(base));
    setAbierto(true);
  };

  const cerrar = useCallback((devolverFoco = true) => {
    setAbierto(false);
    if (devolverFoco) campo.current?.focus();
  }, []);

  useCerrarConAtras(abierto, () => cerrar());

  const aceptar = () => {
    if (borrador) onChange(serializar(borrador));
    cerrar();
  };

  /* Se coloca debajo del campo; si el campo está contra el borde derecho, el
     panel se alinea a su derecha. */
  useLayoutEffect(() => {
    if (!abierto) return;
    const colocar = () => {
      const r = campo.current?.getBoundingClientRect();
      if (!r) return;
      const ancho = panel.current?.offsetWidth ?? 440;
      const alto = panel.current?.offsetHeight ?? 0;
      const margen = 12;
      const libreAbajo = window.innerHeight - margen - (r.bottom + 8);
      const libreArriba = r.top - 8 - margen;
      /* Cabe abajo: debajo del campo. Si no, y arriba hay más lugar, se
         invierte. En ambos casos queda dentro de la ventana (el CSS le da
         `max-height` y scroll si ni así entra). */
      let top: number;
      if (alto <= libreAbajo || libreAbajo >= libreArriba) top = r.bottom + 8;
      else top = Math.max(margen, r.top - 8 - alto);
      top = Math.max(margen, Math.min(top, window.innerHeight - margen - Math.min(alto, window.innerHeight - 2 * margen)));
      if (r.left + ancho > window.innerWidth - margen) {
        setPos({ top, right: Math.max(margen, window.innerWidth - r.right) });
      } else {
        setPos({ top, left: r.left });
      }
    };
    const desplazar = (e: Event) => {
      if (panel.current?.contains(e.target as Node)) return;
      // En táctil, sin el campo a la vista el panel quedaría suelto.
      if (esTactil() && campo.current && !campoALaVista(campo.current)) cerrar(false);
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
  }, [abierto, cerrar]);

  /* La altura del panel se conoce recién al montarse: se recoloca una vez. */
  const montado = pos !== null;
  useLayoutEffect(() => {
    if (!abierto || !montado) return;
    window.dispatchEvent(new Event('resize'));
  }, [abierto, montado]);

  /* Clic fuera cierra sin guardar. */
  useEffect(() => {
    if (!abierto) return;
    const fuera = (e: MouseEvent) => {
      const t = e.target as Node;
      if (panel.current?.contains(t) || campo.current?.contains(t)) return;
      cerrar(false);
    };
    document.addEventListener('mousedown', fuera);
    return () => document.removeEventListener('mousedown', fuera);
  }, [abierto, cerrar]);

  /* Las listas de hora y minutos arrancan centradas en lo elegido. */
  useEffect(() => {
    if (!abierto) return;
    panel.current?.querySelectorAll<HTMLElement>('.dtp-list').forEach((lista) => {
      const sel = lista.querySelector<HTMLElement>('[aria-selected="true"]');
      if (sel) lista.scrollTop = sel.offsetTop - (lista.clientHeight - sel.offsetHeight) / 2;
    });
  }, [abierto]);

  /* El foco entra al día elegido al abrir. */
  useEffect(() => {
    if (!abierto || diaFoco === null) return;
    panel.current?.querySelector<HTMLElement>(`[data-t="${diaFoco}"]`)?.focus();
  }, [abierto, diaFoco, mes]);

  const elegirDia = (t: number) => {
    const d = new Date(t);
    setBorrador((b) => ({ ...(b ?? { ...hoy, h: 9, mi: 0 }), y: d.getFullYear(), mo: d.getMonth(), d: d.getDate() }));
    setDiaFoco(t);
    if (d.getMonth() !== mes.mo || d.getFullYear() !== mes.y) {
      setMes({ y: d.getFullYear(), mo: d.getMonth() });
    }
  };

  const moverMes = (delta: number) => {
    setMes((m) => {
      const n = new Date(m.y, m.mo + delta, 1);
      return { y: n.getFullYear(), mo: n.getMonth() };
    });
  };

  const alTeclear = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      cerrar();
      return;
    }
    const dia = (e.target as HTMLElement).dataset.t;
    if (!dia) return;
    const t = +dia;
    const d = new Date(t);
    const mover = (dias: number) => {
      const n = new Date(d.getFullYear(), d.getMonth(), d.getDate() + dias);
      const ts = n.getTime();
      if (primerDia !== null && ts < primerDia) return;
      setDiaFoco(ts);
      if (n.getMonth() !== mes.mo || n.getFullYear() !== mes.y) {
        setMes({ y: n.getFullYear(), mo: n.getMonth() });
      }
    };
    const semana = (d.getDay() + 6) % 7;
    switch (e.key) {
      case 'ArrowLeft': mover(-1); break;
      case 'ArrowRight': mover(1); break;
      case 'ArrowUp': mover(-7); break;
      case 'ArrowDown': mover(7); break;
      case 'Home': mover(-semana); break;
      case 'End': mover(6 - semana); break;
      case 'PageUp': mover(-new Date(d.getFullYear(), d.getMonth(), 0).getDate()); break;
      case 'PageDown': mover(new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()); break;
      case 'Enter':
      case ' ':
        if (primerDia === null || t >= primerDia) elegirDia(t);
        break;
      default: return;
    }
    e.preventDefault();
  };

  const primero = new Date(mes.y, mes.mo, 1);
  const desfase = (primero.getDay() + 6) % 7;
  const celdas = Array.from({ length: 42 }, (_, i) => new Date(mes.y, mes.mo, 1 - desfase + i));

  const panelDom =
    abierto && pos
      ? createPortal(
          <div
            ref={panel}
            id={`${id}-panel`}
            className="dtp-pop"
            role="dialog"
            aria-label="Elegir fecha y hora"
            style={{ top: pos.top, left: pos.left, right: pos.right }}
            onKeyDown={alTeclear}
          >
            <div className="dtp-body">
              <div className="dtp-cal">
                <div className="dtp-head">
                  <span className="dtp-month" aria-live="polite">
                    {MES[mes.mo]} {mes.y}
                  </span>
                  <div className="dtp-nav">
                    <button type="button" aria-label="Mes anterior" onClick={() => moverMes(-1)}>
                      ‹
                    </button>
                    <button type="button" aria-label="Mes siguiente" onClick={() => moverMes(1)}>
                      ›
                    </button>
                  </div>
                </div>
                <div className="dtp-grid" role="grid" aria-label={`${MES[mes.mo]} ${mes.y}`}>
                  {DIAS.map((x, i) => (
                    <span key={i} className="dtp-dow" aria-hidden="true">
                      {x}
                    </span>
                  ))}
                  {celdas.map((d) => {
                    const t = d.getTime();
                    const fuera = d.getMonth() !== mes.mo;
                    const pasado = primerDia !== null && t < primerDia;
                    const sel = elegido !== null && t === soloDia(elegido);
                    const esHoy = t === soloDia(hoy);
                    return (
                      <button
                        key={t}
                        type="button"
                        role="gridcell"
                        className="dtp-day"
                        data-t={t}
                        data-out={fuera || undefined}
                        disabled={pasado}
                        aria-selected={sel}
                        aria-current={esHoy ? 'date' : undefined}
                        aria-label={`${d.getDate()} de ${MES[d.getMonth()]}`}
                        tabIndex={t === diaFoco ? 0 : -1}
                        onClick={() => elegirDia(t)}
                      >
                        {d.getDate()}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="dtp-time">
                <div className="dtp-col">
                  <span className="dtp-col-h">Hora</span>
                  <div className="dtp-list" role="listbox" aria-label="Hora">
                    {HORAS.map((h) => (
                      <button
                        key={h}
                        type="button"
                        role="option"
                        className="dtp-opt"
                        aria-selected={elegido?.h === h}
                        onClick={() => setBorrador((b) => (b ? { ...b, h } : b))}
                      >
                        {p2(h)}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="dtp-col">
                  <span className="dtp-col-h">Min</span>
                  <div className="dtp-list" role="listbox" aria-label="Minutos">
                    {MINUTOS.map((m) => (
                      <button
                        key={m}
                        type="button"
                        role="option"
                        className="dtp-opt"
                        aria-selected={elegido?.mi === m}
                        onClick={() => setBorrador((b) => (b ? { ...b, mi: m } : b))}
                      >
                        {p2(m)}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            </div>
            <div className="dtp-foot">
              <button
                type="button"
                className="dtp-btn dtp-btn--tonal"
                onClick={() => {
                  const h = desdeDate(new Date());
                  setBorrador((b) => ({ ...h, h: b?.h ?? 9, mi: b?.mi ?? 0 }));
                  setMes({ y: h.y, mo: h.mo });
                  setDiaFoco(soloDia(h));
                }}
              >
                Hoy
              </button>
              <span className="dtp-sp" />
              <button type="button" className="dtp-btn dtp-btn--outline" onClick={() => cerrar()}>
                Cancelar
              </button>
              <button type="button" className="dtp-btn dtp-btn--primary" onClick={aceptar}>
                Aceptar
              </button>
            </div>
          </div>,
          document.body,
        )
      : null;

  return (
    <div className="dtp">
      <button
        ref={campo}
        type="button"
        className="dtp-trigger"
        aria-haspopup="dialog"
        aria-expanded={abierto}
        aria-controls={abierto ? `${id}-panel` : undefined}
        aria-invalid={invalid || undefined}
        aria-label={label}
        aria-required={required || undefined}
        onClick={() => (abierto ? cerrar() : abrir())}
      >
        <span className="dtp-value" data-empty={actual ? undefined : true}>
          {actual ? texto(actual) : 'Elegí fecha y hora'}
        </span>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <rect x="4" y="5.5" width="16" height="14.5" rx="3" />
          <path d="M4 10h16M8.5 3.5v4M15.5 3.5v4" />
        </svg>
      </button>
      {panelDom}
    </div>
  );
}
