import { useEffect, useRef } from 'react';

/*
 * En móvil, el botón «Atrás» de Android (y el gesto) cierra la capa de arriba
 * (menú, desplegable, ventana, flota) en lugar de salir de la pantalla. Una
 * capa por pulsación, en el orden inverso al que se abrieron. En escritorio no
 * hace nada.
 *
 * Donde existe `CloseWatcher` el navegador entrega «Atrás» y Esc a la última
 * capa sin tocar el historial. Sin él, cada capa abierta agrega una entrada con
 * la misma URL y su profundidad en `history.state.capa`; si la capa se cierra
 * por otra vía, la entrada se consume, así no quedan «Atrás» en vacío.
 */
interface Vigia {
  onclose: (() => void) | null;
  destroy(): void;
}

const CloseWatcher = (window as unknown as { CloseWatcher?: new () => Vigia }).CloseWatcher;
const esMovil = window.matchMedia('(hover: none) and (pointer: coarse)').matches;

const capas: Array<() => void> = [];
let retrocediendo = false;
let pendiente: number | undefined;

const profundidad = (): number => window.history.state?.capa ?? 0;

/* Deja tantas entradas como capas abiertas. */
function ajustar() {
  if (retrocediendo) return;
  const actual = profundidad();
  if (actual > capas.length) {
    retrocediendo = true;
    window.history.go(capas.length - actual);
    return;
  }
  for (let n = actual + 1; n <= capas.length; n++) {
    // Se conserva el estado de React Router: misma URL, misma posición.
    window.history.pushState({ ...window.history.state, capa: n }, '');
  }
}

/*
 * En una tarea aparte: así un cierre seguido de una navegación (elegir en el
 * menú) o de otra apertura se resuelve de una sola vez, y el doble montaje de
 * StrictMode no toca el historial.
 */
function programar() {
  window.clearTimeout(pendiente);
  pendiente = window.setTimeout(ajustar);
}

if (esMovil && !CloseWatcher) {
  window.addEventListener('popstate', () => {
    const propio = retrocediendo;
    retrocediendo = false;
    // «Atrás» del usuario: se cierra lo que quedó sin entrada.
    if (!propio && profundidad() < capas.length) capas[capas.length - 1]();
    // También saltea la entrada que dejó una navegación hecha con una capa abierta.
    programar();
  });
}

export function useCerrarConAtras(abierto: boolean, cerrar: () => void) {
  const ultimo = useRef(cerrar);
  useEffect(() => {
    ultimo.current = cerrar;
  });

  useEffect(() => {
    if (!abierto || !esMovil) return;

    if (CloseWatcher) {
      let vigia: Vigia;
      let rearme: number | undefined;
      const armar = () => {
        vigia = new CloseWatcher();
        vigia.onclose = () => {
          ultimo.current();
          // Si la capa no se cerró (está ocupada), vuelve a escuchar.
          rearme = window.setTimeout(armar, 100);
        };
      };
      armar();
      return () => {
        window.clearTimeout(rearme);
        vigia.destroy();
      };
    }

    const capa = () => ultimo.current();
    capas.push(capa);
    programar();
    return () => {
      capas.splice(capas.indexOf(capa), 1);
      programar();
    };
  }, [abierto]);
}
