import bloqueLogotipo from '../assets/brand/bloque/logotipo.svg';
import curvaLogotipo from '../assets/brand/curva/logotipo.svg';
import { useLogoVariante } from '../lib/logoVariante';

/*
 * Logotipo horizontal de IterTrack (isotipo y nombre en Poppins Bold), sin
 * fondo y a una tinta, del design system. El nombre ya viene convertido a
 * trazado: no depende de que cargue la tipografía. Se dibuja como máscara CSS
 * pintada con `--logo-color` (Ctrl + , cambia el color, Ctrl + . la variante;
 * ver `lib/logoVariante.ts`) y, con el modo oscuro del navegador, el CSS del
 * login lo pasa a blanco.
 */
const RELACION = { bloque: '1443 / 400', curva: '1408 / 400' } as const;

export function BrandLogo() {
  const variante = useLogoVariante();
  const src = variante === 'bloque' ? bloqueLogotipo : curvaLogotipo;
  return (
    <span
      className="lg-logo"
      role="img"
      aria-label="IterTrack"
      style={{ ['--logo-src' as string]: `url("${src}")`, aspectRatio: RELACION[variante] }}
    />
  );
}
