import { useSyncExternalStore } from 'react';
import respaldo from '../assets/fondo-mapa.webp';
import { fondoActual, suscribirFondo } from '../lib/fondoMapa';

/*
 * Fondo de Rutas, Camiones y el resto de las secciones sin mapa: el último
 * encuadre del panel, desenfocado. Si el usuario entra directo a una sección y
 * todavía no hay captura, se usa una imagen incluida en la app.
 */
export function FondoMapa() {
  const captura = useSyncExternalStore(suscribirFondo, fondoActual);
  return (
    <div className="it-bg-map" aria-hidden="true">
      <img src={captura ?? respaldo} alt="" draggable={false} />
    </div>
  );
}
