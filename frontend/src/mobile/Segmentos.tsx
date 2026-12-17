import { useCallback, useEffect, useLayoutEffect, useRef, type ReactNode } from 'react';

/*
 * Control segmentado móvil: un riel plano con opciones `.m-chip`. Si no
 * entran, la pista se desplaza adentro del riel, se desvanece del lado donde
 * hay más y deja siempre a la vista la opción elegida.
 */
interface Props {
  label: string;
  /** Clave de la opción elegida; al cambiar, la pista la trae a la vista. */
  activa: string;
  children: ReactNode;
}

/* Lo que se deja libre junto a la elegida: el desvanecido y algo de la vecina. */
const MARGEN = 32;

export function Segmentos({ label, activa, children }: Props) {
  const pista = useRef<HTMLDivElement>(null);
  const montada = useRef(false);

  const marcar = useCallback(() => {
    const el = pista.current;
    if (!el) return;
    el.toggleAttribute('data-antes', el.scrollLeft > 1);
    el.toggleAttribute('data-despues', el.scrollLeft + el.clientWidth < el.scrollWidth - 1);
  }, []);

  const asegurarVisible = useCallback((suave: boolean) => {
    const el = pista.current;
    const elegida = el?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (!el || !elegida || el.clientWidth <= 0) return;

    const rectPista = el.getBoundingClientRect();
    const rectElegida = elegida.getBoundingClientRect();
    const izq = rectElegida.left - rectPista.left + el.scrollLeft;
    const der = rectElegida.right - rectPista.left + el.scrollLeft;
    const ancho = rectElegida.width;
    const maxScroll = Math.max(0, el.scrollWidth - el.clientWidth);

    let destino: number | null = null;
    if (ancho + MARGEN * 2 > el.clientWidth) {
      destino = Math.max(0, Math.min(maxScroll, izq - (el.clientWidth - ancho) / 2));
    } else if (izq - MARGEN < el.scrollLeft) {
      destino = Math.max(0, izq - MARGEN);
    } else if (der + MARGEN > el.scrollLeft + el.clientWidth) {
      destino = Math.min(maxScroll, der + MARGEN - el.clientWidth);
    }

    if (destino !== null && Math.abs(destino - el.scrollLeft) > 1) {
      const animar =
        suave && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      el.scrollTo({ left: destino, behavior: animar ? 'smooth' : 'auto' });
    }
  }, []);

  useLayoutEffect(() => {
    asegurarVisible(montada.current);
    montada.current = true;
    marcar();
  }, [activa, asegurarVisible, marcar]);

  useEffect(() => {
    const el = pista.current;
    if (!el) return;
    const observador = new ResizeObserver(() => {
      asegurarVisible(false);
      marcar();
    });
    observador.observe(el);
    for (const hijo of el.children) observador.observe(hijo);
    return () => observador.disconnect();
  }, [asegurarVisible, marcar]);

  return (
    <div className="m-chips" data-cristal role="group" aria-label={label}>
      <div className="m-chips__pista" ref={pista} onScroll={marcar}>
        {children}
      </div>
    </div>
  );
}
