import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { colorDeBarra } from '../lib/barraSistema';
import { useTema } from '../lib/tema';

const DE_MARCA = '#1b3a99';

/** En el teléfono la barra de estado acompaña la pantalla; en una PC queda el azul de marca. */
export function useBarraSistema(movil: boolean) {
  const { pathname } = useLocation();
  const { tema } = useTema();

  useEffect(() => {
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute('content', movil ? colorDeBarra(pathname, tema) : DE_MARCA);
  }, [movil, pathname, tema]);
}
