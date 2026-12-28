import L from 'leaflet';

/*
 * Leaflet no redibuja los trazos durante el zoom: estira el SVG del zoom anterior,
 * así que la ruta engorda y muestra la forma simplificada de otra escala hasta
 * soltar los dedos. Este dibujante lo evita en los dos casos:
 *
 *   - Pellizco y `flyTo`, que avisan en cada cuadro: vuelve a proyectar el trazo.
 *   - Rueda, botones y doble toque, que son una transición de CSS: en cada cuadro
 *     divide el grosor por lo que el SVG está estirado, hasta que Leaflet redibuja.
 */

/** Lo que se usa de `L.SVG` y sus tipos no declaran (Leaflet 1.9). */
interface Dibujante {
  _container: SVGSVGElement;
  _cuadro?: number;
  _reset(): void;
  _updateTransform(centro: L.LatLng, zoom: number): void;
}

const TrazoRuta = L.SVG.extend({
  _onZoom(this: Dibujante) {
    if (this._cuadro !== undefined) cancelAnimationFrame(this._cuadro);
    this._cuadro = undefined;
    for (const trazo of this._container.querySelectorAll('path')) trazo.style.strokeWidth = '';
    this._reset();
  },

  _onAnimZoom(this: Dibujante, evento: L.ZoomAnimEvent) {
    if (this._cuadro !== undefined) cancelAnimationFrame(this._cuadro);
    this._updateTransform(evento.center, evento.zoom);
    const compensar = () => {
      const svg = this._container;
      const escala = svg.getBoundingClientRect().width / Number(svg.getAttribute('width'));
      /* Sin tamaño (mapa oculto o ya quitado) no hay nada que compensar. */
      if (!Number.isFinite(escala) || escala <= 0) return;
      for (const trazo of svg.querySelectorAll('path')) {
        trazo.style.strokeWidth = String(Number(trazo.getAttribute('stroke-width')) / escala);
      }
      this._cuadro = requestAnimationFrame(compensar);
    };
    compensar();
  },
}) as unknown as new (opciones?: L.RendererOptions) => L.SVG;

/** `margen`: cuánto dibuja fuera de la pantalla, en proporción a su tamaño. */
export function crearTrazoRuta(margen: number): L.SVG {
  return new TrazoRuta({ padding: margen });
}
