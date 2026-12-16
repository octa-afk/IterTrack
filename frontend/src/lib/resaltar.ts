/*
 * Marca, dentro de un texto, lo que coincide con lo que escribió el usuario.
 *
 * Es permisivo a propósito: el buscador devuelve lugares aunque haya errores de
 * tipeo («pato olmos» encuentra «Patio Olmos») y la negrita tiene que seguir esa
 * misma lógica. Se compara palabra por palabra, sin tildes ni mayúsculas:
 *
 * - una palabra escrita que es el comienzo de la del texto coincide («colo» →
 *   «Colón»);
 * - o difiere hasta en dos letras de la palabra entera, o hasta en una del
 *   comienzo («pato» → «Patio», «colom» → «Colón»);
 * - las de menos de tres letras y los números solo coinciden por comienzo exacto,
 *   para no marcar «de» o «1234» en cualquier lado.
 */
export interface Tramo {
  texto: string;
  coincide: boolean;
}

export function sinTildes(texto: string): string {
  return texto.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
}

/** Distancia de edición (Levenshtein) con corte: devuelve `max + 1` si se pasa. */
export function distancia(a: string, b: string, max: number): number {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  let previa = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const actual = [i];
    let minimo = i;
    for (let j = 1; j <= b.length; j++) {
      const costo = a[i - 1] === b[j - 1] ? 0 : 1;
      actual[j] = Math.min(previa[j] + 1, actual[j - 1] + 1, previa[j - 1] + costo);
      if (actual[j] < minimo) minimo = actual[j];
    }
    if (minimo > max) return max + 1;
    previa = actual;
  }
  return previa[b.length];
}

function coincidePalabra(palabra: string, escritas: string[]): boolean {
  return escritas.some((e) => {
    if (palabra.startsWith(e)) return true;
    if (e.length < 3 || /^\d+$/.test(e) || /^\d+$/.test(palabra)) return false;
    return (
      distancia(e, palabra, 2) <= 2 ||
      distancia(e, palabra.slice(0, e.length), 1) <= 1
    );
  });
}

const PALABRA = /[\p{L}\p{N}]+/gu;

/** Parte `texto` en tramos, marcando los que coinciden con `consulta`. */
export function resaltar(texto: string, consulta: string): Tramo[] {
  const escritas = (sinTildes(consulta).match(PALABRA) ?? []).filter(Boolean);
  if (!texto) return [];
  if (!escritas.length) return [{ texto, coincide: false }];

  const tramos: Tramo[] = [];
  let cursor = 0;
  const agregar = (fragmento: string, coincide: boolean) => {
    if (!fragmento) return;
    const ultimo = tramos[tramos.length - 1];
    if (ultimo && ultimo.coincide === coincide) ultimo.texto += fragmento;
    else tramos.push({ texto: fragmento, coincide });
  };

  for (const m of texto.matchAll(PALABRA)) {
    const inicio = m.index ?? 0;
    agregar(texto.slice(cursor, inicio), false);
    agregar(m[0], coincidePalabra(sinTildes(m[0]), escritas));
    cursor = inicio + m[0].length;
  }
  agregar(texto.slice(cursor), false);

  // Una coma o un espacio entre dos palabras marcadas no parte la negrita.
  for (let i = 1; i < tramos.length - 1; i++) {
    const t = tramos[i];
    if (!t.coincide && /^\s+$/.test(t.texto) && tramos[i - 1].coincide && tramos[i + 1].coincide) {
      t.coincide = true;
    }
  }
  const unidos: Tramo[] = [];
  for (const t of tramos) {
    const ultimo = unidos[unidos.length - 1];
    if (ultimo && ultimo.coincide === t.coincide) ultimo.texto += t.texto;
    else unidos.push({ ...t });
  }
  return unidos;
}
