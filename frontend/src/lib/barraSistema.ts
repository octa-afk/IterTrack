/*
 * Color de la barra de estado del teléfono (`<meta name="theme-color">`): blanco
 * sobre el mapa claro, el fondo del mapa sobre el oscuro y, en las demás
 * pantallas, el de cada una. La barra de navegación de abajo no se cambia desde
 * acá: con la app instalada, Chrome la pinta con el `theme_color` del
 * manifiesto, que es fijo (blanco).
 */
type Pantalla = 'mapa' | 'seccion' | 'acceso';

const COLORES: Record<'light' | 'dark', Record<Pantalla, string>> = {
  light: { mapa: '#ffffff', seccion: '#e8eef9', acceso: '#eef3fa' },
  dark: { mapa: '#131b26', seccion: '#0b1120', acceso: '#070d1b' },
};

const SECCIONES = ['/fleet', '/viajes', '/geocercas', '/reportes', '/ajustes'];

export function colorDeBarra(ruta: string, tema: 'light' | 'dark'): string {
  const pantalla = ruta === '/map' ? 'mapa' : SECCIONES.includes(ruta) ? 'seccion' : 'acceso';
  return COLORES[tema][pantalla];
}
