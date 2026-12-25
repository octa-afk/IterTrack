/*
 * Ayudas para los desplegables que se anclan a un campo desde un portal
 * (`Select`, `DateTimePicker`, `RowMenu`). En táctil, si el campo deja de verse
 * el desplegable se cierra: suelto quedaría tapando otra cosa.
 */

export const esTactil = () => window.matchMedia('(hover: none) and (pointer: coarse)').matches;

/* El contenedor que desplaza al campo, aunque hoy no tenga de más. */
export function contenedorDesplazable(nodo: HTMLElement): HTMLElement | null {
  for (let e = nodo.parentElement; e; e = e.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(e).overflowY)) return e;
  }
  return null;
}

/* Franja vertical donde el campo se ve: bajo la barra superior móvil, dentro de
   lo que lo desplaza y por encima del teclado. */
export function areaVisible(campo: HTMLElement): { arriba: number; abajo: number } {
  const vv = window.visualViewport;
  let arriba = vv?.offsetTop ?? 0;
  let abajo = arriba + (vv?.height ?? window.innerHeight);
  const marco = contenedorDesplazable(campo)?.getBoundingClientRect();
  if (marco) {
    arriba = Math.max(arriba, marco.top);
    abajo = Math.min(abajo, marco.bottom);
  }
  const barra = campo.closest('.m-screen')?.querySelector('.m-appbar');
  if (barra && !barra.contains(campo)) {
    arriba = Math.max(arriba, barra.getBoundingClientRect().bottom);
  }
  return { arriba, abajo };
}

export function campoALaVista(campo: HTMLElement): boolean {
  const r = campo.getBoundingClientRect();
  const { arriba, abajo } = areaVisible(campo);
  // Un píxel de tolerancia por los redondeos del desplazamiento.
  return r.top >= arriba - 1 && r.bottom <= abajo + 1;
}
