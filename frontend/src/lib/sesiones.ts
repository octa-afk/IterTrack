/*
 * Cerrar las demás sesiones (o cambiar la contraseña) también desconecta las
 * aplicaciones MCP. Este aviso deja que la tarjeta de aplicaciones vuelva a
 * leer su lista sin recargar la página.
 */
export const SESIONES_CERRADAS = 'itertrack:sesiones-cerradas';

export function avisarSesionesCerradas() {
  window.dispatchEvent(new Event(SESIONES_CERRADAS));
}
