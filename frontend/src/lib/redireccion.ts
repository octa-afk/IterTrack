/*
 * A dónde puede mandar el navegador el flujo de autorización. Sin imports: la
 * prueba `tests/test_mcp_frontend.py` ejecuta este archivo directo con Node.
 */
const PREFIJO_VUELTA = '/autorizar?';

/** Esquemas que ejecutan código o leen archivos: nunca se navega a ellos. */
const ESQUEMAS_PROHIBIDOS = new Set(['javascript:', 'data:', 'vbscript:', 'blob:', 'file:']);

/**
 * Valida el parámetro `volver` del login: sólo la pantalla de autorización de
 * esta app. Cualquier otra cosa (otro host, otra ruta, un esquema) se descarta.
 */
export function rutaDeVuelta(valor: string | null): string | null {
  if (!valor || !valor.startsWith(PREFIJO_VUELTA)) return null;
  // El navegador trata `\` como `/` e ignora tabs y saltos de línea.
  // eslint-disable-next-line no-control-regex
  if (/[\\\u0000-\u001f\u007f]/.test(valor)) return null;
  return valor;
}

/*
 * «Continuar con Google» sale de la app y `volver` no entra en una cookie: se
 * guarda en la pestaña y al volver se valida otra vez.
 */
const CLAVE_VUELTA = 'itertrack_google_volver';

export function guardarVuelta(volver: string | null): void {
  if (volver) sessionStorage.setItem(CLAVE_VUELTA, volver);
  else sessionStorage.removeItem(CLAVE_VUELTA);
}

export function leerVuelta(): string | null {
  return rutaDeVuelta(sessionStorage.getItem(CLAVE_VUELTA));
}

/** Login que al terminar retoma la solicitud de autorización. */
export function rutaDeLogin(solicitud: string): string {
  const vuelta = `${PREFIJO_VUELTA}solicitud=${encodeURIComponent(solicitud)}`;
  return `/?volver=${encodeURIComponent(vuelta)}`;
}

/**
 * Segunda barrera sobre `redirect_to` (la primera es el registro en el
 * servidor): tiene que ser una URL absoluta con un esquema que no sea peligroso.
 */
export function redireccionSegura(destino: string): boolean {
  try {
    return !ESQUEMAS_PROHIBIDOS.has(new URL(destino).protocol);
  } catch {
    return false;
  }
}
