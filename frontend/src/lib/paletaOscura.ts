import type maplibregl from 'maplibre-gl';
import { estiloCargado } from './capasMapa';

/*
 * Paleta del mapa en modo oscuro (tomada de una referencia de mapa nocturno):
 * fondo azul grisáceo muy oscuro, manchas azuladas en lo urbano, parques en verde
 * petróleo, calles en grises azulados que se aclaran con la jerarquía y etiquetas
 * en azul grisáceo claro. Se aplica capa por capa sobre el estilo claro de
 * OpenFreeMap, recién cargado: el cambio de tema recarga el estilo, así que nunca
 * hay que deshacer nada.
 */
export const PALETA_OSCURA = {
  fondo: '#131b26',
  urbano: '#142234',
  parque: '#0e2328',
  agua: '#0b1e33',
  calle: '#3d4758',
  calleBorde: '#252e3d',
  arteria: '#5a6478',
  arteriaBorde: '#353e50',
  autopista: '#7a8496',
  autopistaBorde: '#434c5e',
  ferrocarril: '#4a5366',
  limite: '#3a4660',
  texto: '#7188b2',
  textoSuave: '#657596',
  textoAgua: '#4d7aa8',
  halo: '#131b26',
} as const;

type Capa = { id: string; type: string; 'source-layer'?: string; paint?: Record<string, unknown> };

function colorDeLinea(id: string): string {
  const borde = id.includes('casing');
  if (/motorway|trunk/.test(id)) return borde ? PALETA_OSCURA.autopistaBorde : PALETA_OSCURA.autopista;
  if (/primary|secondary|tertiary/.test(id)) return borde ? PALETA_OSCURA.arteriaBorde : PALETA_OSCURA.arteria;
  if (/railway|rail|cablecar|ferry/.test(id)) return PALETA_OSCURA.ferrocarril;
  return borde ? PALETA_OSCURA.calleBorde : PALETA_OSCURA.calle;
}

function colorDeRelleno(id: string, capaFuente: string): string | null {
  if (capaFuente === 'water') return PALETA_OSCURA.agua;
  if (capaFuente === 'park' || id.startsWith('landcover-wood') || id.startsWith('landcover-grass')) {
    return PALETA_OSCURA.parque;
  }
  if (capaFuente === 'landuse') return PALETA_OSCURA.urbano;
  if (capaFuente === 'transportation' || capaFuente === 'aeroway') return PALETA_OSCURA.calle;
  if (capaFuente === 'landcover') return PALETA_OSCURA.fondo;
  return null;
}

export function aplicarPaletaOscura(mapa: maplibregl.Map) {
  if (!estiloCargado(mapa)) return;
  const capas = mapa.getStyle().layers as Capa[];
  for (const capa of capas) {
    const fuente = capa['source-layer'] ?? '';
    const paint = capa.paint ?? {};
    try {
      if (capa.type === 'background') {
        mapa.setPaintProperty(capa.id, 'background-color', PALETA_OSCURA.fondo);
      } else if (capa.type === 'fill') {
        if (fuente === 'building') {
          mapa.setPaintProperty(capa.id, 'fill-opacity', 0);
          continue;
        }
        const color = colorDeRelleno(capa.id, fuente);
        if (color) mapa.setPaintProperty(capa.id, 'fill-color', color);
        if ('fill-outline-color' in paint) {
          mapa.setPaintProperty(capa.id, 'fill-outline-color', color ?? PALETA_OSCURA.fondo);
        }
      } else if (capa.type === 'line') {
        if (fuente === 'waterway') mapa.setPaintProperty(capa.id, 'line-color', PALETA_OSCURA.agua);
        else if (fuente === 'boundary') mapa.setPaintProperty(capa.id, 'line-color', PALETA_OSCURA.limite);
        else if (fuente === 'transportation' || fuente === 'aeroway') {
          mapa.setPaintProperty(capa.id, 'line-color', colorDeLinea(capa.id));
        }
      } else if (capa.type === 'symbol') {
        const agua = fuente === 'water_name' || fuente === 'waterway';
        const lugar = fuente === 'place';
        if ('text-color' in paint) {
          mapa.setPaintProperty(
            capa.id,
            'text-color',
            agua ? PALETA_OSCURA.textoAgua : lugar ? PALETA_OSCURA.texto : PALETA_OSCURA.textoSuave,
          );
        }
        if ('text-halo-color' in paint) mapa.setPaintProperty(capa.id, 'text-halo-color', PALETA_OSCURA.halo);
      }
    } catch {
      /* una capa que no admite esa propiedad no puede romper el resto del mapa */
    }
  }
}
