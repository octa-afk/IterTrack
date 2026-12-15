import { useSyncExternalStore } from 'react';

/*
 * Tema claro/oscuro. La elección se guarda en `localStorage` (`itertrack_tema`);
 * sin elección manda el sistema (`prefers-color-scheme`) y se sigue su cambio.
 * El resultado vive siempre en `<html data-theme="light|dark">`, y todo el CSS de
 * tema cuelga de ese atributo: nada lee `prefers-color-scheme` por su cuenta.
 */
export type Tema = 'light' | 'dark';

const CLAVE = 'itertrack_tema';
const consulta = window.matchMedia('(prefers-color-scheme: dark)');
const oyentes = new Set<() => void>();

function guardado(): Tema | null {
  try {
    const valor = localStorage.getItem(CLAVE);
    return valor === 'light' || valor === 'dark' ? valor : null;
  } catch {
    return null;
  }
}

let eleccion: Tema | null = guardado();

export function temaActual(): Tema {
  return eleccion ?? (consulta.matches ? 'dark' : 'light');
}

function aplicar() {
  const tema = temaActual();
  const raiz = document.documentElement;
  raiz.dataset.theme = tema;
  raiz.style.colorScheme = tema;
  oyentes.forEach((oyente) => oyente());
}

consulta.addEventListener('change', () => {
  if (eleccion === null) aplicar();
});

/** Se llama una vez al cargar, antes de montar React, para que no haya parpadeo. */
export function iniciarTema() {
  aplicar();
}

export function alternarTema() {
  eleccion = temaActual() === 'dark' ? 'light' : 'dark';
  try {
    localStorage.setItem(CLAVE, eleccion);
  } catch {
    /* sin almacenamiento: vale para esta sesión */
  }
  aplicar();
}

export const suscribirTema = (oyente: () => void) => {
  oyentes.add(oyente);
  return () => {
    oyentes.delete(oyente);
  };
};

export function useTema(): { tema: Tema; alternar: () => void } {
  const tema = useSyncExternalStore(suscribirTema, temaActual);
  return { tema, alternar: alternarTema };
}
