/*
 * Los códigos con los que el servidor vuelve de Google (`?google=`). Son fijos:
 * cualquier otro valor se ignora, así la dirección no puede escribir texto en
 * la pantalla. Sin imports: `tests/test_google_login.py` lo ejecuta con Node.
 */
const AL_ENTRAR: Record<string, string> = {
  sin_cuenta:
    'Esa cuenta de Google no está vinculada. Ingresá con tu usuario y contraseña y vinculala en Ajustes.',
  deshabilitada: 'Usuario deshabilitado',
  cancelado: 'Cancelaste el ingreso con Google.',
  vencido: 'El intento venció. Probá de nuevo.',
  error: 'No pudimos ingresar con Google. Probá de nuevo en unos minutos.',
};

const AL_VINCULAR: Record<string, string> = {
  deshabilitada: 'Usuario deshabilitado',
  ya_usada: 'Esa cuenta de Google ya está vinculada a otro usuario.',
  cancelado: 'Cancelaste la vinculación con Google.',
  vencido: 'El intento venció. Probá de nuevo.',
  error: 'No pudimos vincular Google. Probá de nuevo en unos minutos.',
};

const buscar = (mensajes: Record<string, string>, codigo: string | null): string =>
  codigo !== null && Object.hasOwn(mensajes, codigo) ? mensajes[codigo] : '';

export const errorAlEntrar = (codigo: string | null): string => buscar(AL_ENTRAR, codigo);

export const errorAlVincular = (codigo: string | null): string => buscar(AL_VINCULAR, codigo);

/** Aviso de que ya no hay Google vinculado, para quien lo estaba mostrando. */
export const GOOGLE_DESVINCULADO = 'itertrack:google-desvinculado';
