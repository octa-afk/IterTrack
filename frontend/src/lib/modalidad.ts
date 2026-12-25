/*
 * Marca en `<html data-teclado>` que se está navegando con teclado. En táctil,
 * sin esa marca no se pintan aros de foco (ver el final de `mobile.css`); con un
 * teclado externo, Tab o las flechas los devuelven y un toque los quita.
 */
const FLECHAS = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End'];

export function iniciarModalidad() {
  const raiz = document.documentElement;
  document.addEventListener(
    'keydown',
    (e) => {
      // En un campo, las flechas mueven el cursor: no dicen nada del foco.
      const enCampo = e.target instanceof Element && e.target.matches('input, textarea');
      if (e.key === 'Tab' || (!enCampo && FLECHAS.includes(e.key))) raiz.dataset.teclado = '';
    },
    true,
  );
  document.addEventListener('pointerdown', () => delete raiz.dataset.teclado, true);
}
