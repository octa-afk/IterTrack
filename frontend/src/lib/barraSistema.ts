/*
 * Color de la barra de estado del teléfono (`<meta name="theme-color">`): la
 * del mapa en el Panel y la del fondo en las demás pantallas. La barra de
 * navegación de abajo no se cambia desde acá: con la app instalada, Chrome la
 * pinta con el `theme_color` del manifiesto, que es fijo (el del mapa claro).
 */
type Pantalla = 'mapa' | 'seccion' | 'acceso';

const COLORES: Record<'light' | 'dark', Record<Pantalla, string>> = {
  light: { mapa: '#f3eeea', seccion: '#e8eef9', acceso: '#eef3fa' },
  dark: { mapa: '#131b26', seccion: '#0b1120', acceso: '#070d1b' },
};

const SECCIONES = ['/fleet', '/viajes', '/reportes', '/ajustes'];

export function colorDeBarra(ruta: string, tema: 'light' | 'dark'): string {
  const pantalla = ruta === '/map' ? 'mapa' : SECCIONES.includes(ruta) ? 'seccion' : 'acceso';
  return COLORES[tema][pantalla];
}
