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

  useLayoutEffect(() => {
    const el = pista.current;
    const elegida = el?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (el && elegida) {
      const inicio = elegida.offsetLeft - MARGEN;
      const fin = elegida.offsetLeft + elegida.offsetWidth + MARGEN - el.clientWidth;
      const left = inicio < el.scrollLeft ? inicio : fin > el.scrollLeft ? fin : null;
      const suave =
        montada.current && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (left !== null) el.scrollTo({ left, behavior: suave ? 'smooth' : 'auto' });
    }
    montada.current = true;
    marcar();
  }, [activa, marcar]);

  useEffect(() => {
    const observador = new ResizeObserver(marcar);
    if (pista.current) observador.observe(pista.current);
    return () => observador.disconnect();
  }, [marcar]);

  return (
    <div className="m-chips" role="group" aria-label={label}>
      <div className="m-chips__pista" ref={pista} onScroll={marcar}>
        {children}
      </div>
    </div>
  );
}
