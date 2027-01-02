import { useLayoutEffect, useRef } from 'react';

/*
 * Selector de píldoras: una opción elegida sobre un riel, igual en todas las
 * secciones. El relleno es un solo elemento que se desliza hasta la elegida; se
 * mide el botón porque cada etiqueta tiene su ancho.
 */
export function Pildoras<T extends string>({
  etiqueta,
  opciones,
  valor,
  onElegir,
  clase,
}: {
  etiqueta: string;
  opciones: readonly { value: T; label: string }[];
  valor: T;
  onElegir: (valor: T) => void;
  clase?: string;
}) {
  const riel = useRef<HTMLDivElement>(null);
  const relleno = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const caja = riel.current;
    const marca = relleno.current;
    if (!caja || !marca) return;
    const ubicar = () => {
      const elegido = caja.querySelector<HTMLElement>("[aria-pressed='true']");
      marca.hidden = !elegido?.offsetWidth;
      if (!elegido) return;
      marca.style.width = `${elegido.offsetWidth}px`;
      marca.style.transform = `translateX(${elegido.offsetLeft}px)`;
    };
    ubicar();
    /* La primera ubicación no se anima: recién después se habilita la transición. */
    const cuadro = requestAnimationFrame(() => {
      marca.dataset.listo = '';
    });
    /* Cambia el ancho al cargar la fuente, al abrir una pestaña o al plegar el lateral. */
    const observador = new ResizeObserver(ubicar);
    observador.observe(caja);
    return () => {
      cancelAnimationFrame(cuadro);
      observador.disconnect();
    };
  }, [valor, opciones.length]);

  return (
    <div ref={riel} className={`pildoras${clase ? ` ${clase}` : ''}`} role="group" aria-label={etiqueta}>
      <span ref={relleno} className="pildoras-relleno" aria-hidden="true" hidden />
      {opciones.map((opcion) => (
        <button
          key={opcion.value}
          type="button"
          aria-pressed={valor === opcion.value}
          onClick={() => onElegir(opcion.value)}
        >
          {opcion.label}
        </button>
      ))}
    </div>
  );
}
