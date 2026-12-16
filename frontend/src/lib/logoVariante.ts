import { useEffect, useSyncExternalStore } from 'react';

import faviconBloque from '../assets/brand/bloque/favicon.svg?raw';
import faviconCurva from '../assets/brand/curva/favicon.svg?raw';

/*
 * Prueba de logo para comparar a ojo, sin tocar el código:
 *
 *   Ctrl + .  alterna la variante: `bloque` (dos bloques en ruta) o `curva` (la «S»).
 *   Ctrl + ,  cambia el color de la variante que está a la vista.
 *
 * Cada variante recuerda su propio color. Elección y colores quedan en
 * `localStorage` (`itertrack_logo`, `itertrack_logo_color_<variante>`). Los
 * logos son de una sola tinta y se pintan con una máscara CSS que toma
 * `--logo-color` de `<html>`; sobre fondos oscuros siguen siendo blancos. El
 * ícono de la pestaña también toma la variante y el color.
 */
export type LogoVariante = 'bloque' | 'curva';

export const COLORES_LOGO = [
  { nombre: 'Negro', valor: '#070d1b' },
  { nombre: 'Azul noche', valor: '#0b1b3f' },
  { nombre: 'Azul oscuro', valor: '#1b3a99' },
  { nombre: 'Azul', valor: '#2a52c4' },
] as const;

const DEFECTO: Record<LogoVariante, number> = { bloque: 2, curva: 0 };
const FAVICON_SVG: Record<LogoVariante, string> = { bloque: faviconBloque, curva: faviconCurva };

function leer(clave: string): string | null {
  try {
    return localStorage.getItem(clave);
  } catch {
    return null;
  }
}

function guardar(clave: string, valor: string) {
  try {
    localStorage.setItem(clave, valor);
  } catch {
    /* sin almacenamiento: vale para esta sesión */
  }
}

function indiceGuardado(variante: LogoVariante): number {
  const n = Number(leer(`itertrack_logo_color_${variante}`));
  return Number.isInteger(n) && n >= 0 && n < COLORES_LOGO.length ? n : DEFECTO[variante];
}

let variante: LogoVariante = leer('itertrack_logo') === 'curva' ? 'curva' : 'bloque';
const colores: Record<LogoVariante, number> = {
  bloque: indiceGuardado('bloque'),
  curva: indiceGuardado('curva'),
};
const oyentes = new Set<() => void>();

function aplicar() {
  const color = COLORES_LOGO[colores[variante]].valor;
  document.documentElement.style.setProperty('--logo-color', color);
  const enlace = document.querySelector<HTMLLinkElement>('link[rel="icon"][type="image/svg+xml"]');
  if (enlace) {
    const svg = FAVICON_SVG[variante].replace(/(<rect[^>]*fill=")#[0-9a-fA-F]{3,8}(")/, `$1${color}$2`);
    enlace.href = `data:image/svg+xml,${encodeURIComponent(svg)}`;
  }
  oyentes.forEach((avisar) => avisar());
}

export function alternarLogo() {
  variante = variante === 'bloque' ? 'curva' : 'bloque';
  guardar('itertrack_logo', variante);
  aplicar();
}

export function cambiarColorLogo() {
  colores[variante] = (colores[variante] + 1) % COLORES_LOGO.length;
  guardar(`itertrack_logo_color_${variante}`, String(colores[variante]));
  aplicar();
}

function suscribir(avisar: () => void) {
  oyentes.add(avisar);
  return () => oyentes.delete(avisar);
}

export function useLogoVariante(): LogoVariante {
  return useSyncExternalStore(suscribir, () => variante, () => 'bloque');
}

/** Atajos globales Ctrl + . y Ctrl + , (se montan una sola vez, en `App`). */
export function useAtajoLogo() {
  useEffect(() => {
    aplicar();
    const alPresionar = (e: KeyboardEvent) => {
      if (!e.ctrlKey || e.altKey || e.metaKey) return;
      if (e.key === '.') {
        e.preventDefault();
        alternarLogo();
      } else if (e.key === ',') {
        e.preventDefault();
        cambiarColorLogo();
      }
    };
    window.addEventListener('keydown', alPresionar);
    return () => window.removeEventListener('keydown', alPresionar);
  }, []);
}
