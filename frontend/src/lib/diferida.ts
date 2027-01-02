import { lazy, type ComponentType } from 'react';

type Carga = () => Promise<{ default: ComponentType }>;
type Diferida = ReturnType<typeof lazy<ComponentType>> & { adelantar: Carga };

/** `lazy` que además se puede pedir antes de mostrarla. */
export function diferida(carga: Carga): Diferida {
  return Object.assign(lazy(carga), { adelantar: carga });
}

/** Pide las pantallas cuando el navegador queda libre, para que cambiar de sección sea inmediato. */
export function adelantar(pantallas: Diferida[]): () => void {
  const pedir = () => {
    /* Sin red no pasa nada: se vuelve a pedir al entrar. */
    for (const pantalla of pantallas) pantalla.adelantar().catch(() => {});
  };
  if ('requestIdleCallback' in window) {
    const id = window.requestIdleCallback(pedir, { timeout: 4000 });
    return () => window.cancelIdleCallback(id);
  }
  const id = setTimeout(pedir, 1500);
  return () => clearTimeout(id);
}

const RECARGA = 'itertrack-recarga';

/*
 * Tras un despliegue, una pestaña vieja pide archivos que ya no existen: se
 * recarga una vez para tomar la versión nueva.
 */
export function recargarSiCambioLaVersion(): void {
  window.addEventListener('vite:preloadError', (evento) => {
    try {
      const ultima = Number(sessionStorage.getItem(RECARGA));
      if (Date.now() - ultima < 30_000) return;
      sessionStorage.setItem(RECARGA, String(Date.now()));
    } catch {
      return;
    }
    evento.preventDefault();
    window.location.reload();
  });
}
