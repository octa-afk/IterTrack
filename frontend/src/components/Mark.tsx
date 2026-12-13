import bloqueIsotipo from '../assets/brand/bloque/isotipo.svg';
import curvaIsotipo from '../assets/brand/curva/isotipo.svg';
import curvaCompacto from '../assets/brand/curva/isotipo-compacto.svg';
import { useLogoVariante } from '../lib/logoVariante';

/*
 * Isotipo de IterTrack, sin fondo y a una tinta (archivos del design system).
 * Hay dos variantes que se alternan con Ctrl + . y su color cambia con
 * Ctrl + , (ver `lib/logoVariante.ts`): `bloque` y `curva` (la «S»). Lo
 * comparten el lateral, la pastilla del mapa, el menú móvil y el registro.
 *
 * Se dibuja como máscara CSS pintada con `--logo-color`, para poder cambiar el
 * color sin otro archivo. `blanco` va sobre fondos oscuros (el panel de marca
 * del registro) y `compacto` por debajo de 32 px, donde el trazo de la curva
 * completa se pierde; el bloque no tiene versión compacta. El tamaño lo fija
 * el CSS de cada lugar; `data-logo` deja ajustar la escala de cada variante
 * (la curva trae margen interno y el bloque no).
 */
export function Mark({
  decorative = false,
  blanco = false,
  compacto = false,
}: {
  decorative?: boolean;
  blanco?: boolean;
  compacto?: boolean;
}) {
  const variante = useLogoVariante();
  const src = variante === 'bloque' ? bloqueIsotipo : compacto ? curvaCompacto : curvaIsotipo;
  return (
    <span
      className="mark"
      data-logo={variante}
      data-tono={blanco ? 'blanco' : undefined}
      style={{ ['--logo-src' as string]: `url("${src}")` }}
      {...(decorative ? { 'aria-hidden': true } : { role: 'img', 'aria-label': 'IterTrack' })}
    />
  );
}
