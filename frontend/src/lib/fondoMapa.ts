import { baseActual } from './mapHandle';

/*
 * Fondo de las secciones sin mapa: una captura estática del último encuadre
 * del panel, que `FondoMapa` dibuja desenfocada detrás del cristal.
 *
 * No se usa el mapa en vivo como fondo: seguir dibujando WebGL y además
 * desenfocarlo detrás de paneles con `backdrop-filter` es lo más caro que
 * puede hacer la pantalla, y en esas secciones el mapa ni se lee. La captura
 * sale chica (el fondo va desenfocado) y se toma al salir del panel.
 */
const ANCHO = 640;
const CALIDAD = 0.6;
const ESPERA_MS = 1000;

let captura: string | null = null;
const oyentes = new Set<() => void>();

export function suscribirFondo(oyente: () => void): () => void {
  oyentes.add(oyente);
  return () => {
    oyentes.delete(oyente);
  };
}

export function fondoActual(): string | null {
  return captura;
}

function copiar(origen: HTMLCanvasElement): string | null {
  if (!origen.width || !origen.height) return null;
  const copia = document.createElement('canvas');
  copia.width = ANCHO;
  copia.height = Math.round((ANCHO * origen.height) / origen.width);
  const ctx = copia.getContext('2d');
  if (!ctx) return null;
  try {
    ctx.drawImage(origen, 0, 0, copia.width, copia.height);
    return copia.toDataURL('image/jpeg', CALIDAD);
  } catch {
    /* Canvas contaminado por un tile sin CORS: queda la imagen de respaldo. */
    return null;
  }
}

/*
 * Un canvas WebGL suele devolver una imagen en blanco si se lee fuera del
 * cuadro en que se dibujó, así que se pide un repintado y se copia dentro del
 * evento `render`, sin `preserveDrawingBuffer`.
 */
export function capturarFondoMapa(): Promise<void> {
  const mapa = baseActual();
  /* Un mapa a medio cargar se copia en negro: mejor la captura anterior o la de respaldo. */
  if (!mapa?.isStyleLoaded()) return Promise.resolve();
  return new Promise((resolver) => {
    const terminar = () => {
      window.clearTimeout(espera);
      mapa.off('render', alRenderizar);
      resolver();
    };
    const alRenderizar = () => {
      const imagen = copiar(mapa.getCanvas());
      if (imagen) {
        captura = imagen;
        oyentes.forEach((oyente) => oyente());
      }
      terminar();
    };
    const espera = window.setTimeout(terminar, ESPERA_MS);
    mapa.on('render', alRenderizar);
    mapa.triggerRepaint();
  });
}
