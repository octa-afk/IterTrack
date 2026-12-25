import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '../api/client';
import {
  downloadReport,
  fetchReportCsv,
  getDrives,
  getLogs,
  getPositions,
  getStops,
  getSummary,
  type ReportKind,
  type ReportQuery,
  saveFile,
} from '../api/reports';
import { listTrucks } from '../api/trucks';
import type { Truck } from '../api/types';
import { StateIcon } from '../components/StateIcon';
import {
  MOTIVOS,
  aValorLocal,
  coordenada,
  distancia,
  duracion,
  fecha,
  rangoDe,
  velocidad,
  type Periodo,
} from '../lib/reportes';
import { useDashboard } from './useDashboard';

/*
 * Lógica compartida de Reportes: lo que ya guarda la ingesta, listado y
 * descargable. La usan `ReportsPage` (tabla) y `MobileReportsPage` (tarjetas);
 * cada reporte sólo aporta sus columnas (`construirTabla`). Nada de polling: es
 * historia, se consulta al cambiar un filtro o al pedir «Actualizar».
 */
export const REPORTES: { kind: ReportKind; label: string; ayuda: string }[] = [
  { kind: 'summary', label: 'Resumen', ayuda: 'Distancia, tiempos y velocidades por camión.' },
  { kind: 'drives', label: 'Recorridos', ayuda: 'Tramos en movimiento de cada camión.' },
  { kind: 'stops', label: 'Detenciones', ayuda: 'Lugares donde el camión estuvo detenido.' },
  { kind: 'positions', label: 'Posiciones', ayuda: 'Cada punto medido, del más nuevo al más viejo.' },
  { kind: 'logs', label: 'Registros', ayuda: 'Lo que enviaron los equipos, aceptado o rechazado.' },
];

interface Tabla {
  /** `ancho`: en tarjetas, la celda ocupa toda la fila. */
  /** `crudo`: mensaje del equipo, que en móvil se pliega. */
  cabecera: { label: string; num?: boolean; ancho?: boolean; crudo?: boolean }[];
  filas: { key: string | number; celdas: ReactNode[] }[];
  truncada: boolean;
}

type Datos =
  | { kind: 'summary'; rows: Awaited<ReturnType<typeof getSummary>> }
  | { kind: 'drives'; rows: Awaited<ReturnType<typeof getDrives>> }
  | { kind: 'stops'; rows: Awaited<ReturnType<typeof getStops>> }
  | { kind: 'positions'; rows: Awaited<ReturnType<typeof getPositions>> }
  | { kind: 'logs'; rows: Awaited<ReturnType<typeof getLogs>> };

async function pedir(kind: ReportKind, q: ReportQuery): Promise<Datos> {
  switch (kind) {
    case 'summary':
      return { kind, rows: await getSummary(q) };
    case 'drives':
      return { kind, rows: await getDrives(q) };
    case 'stops':
      return { kind, rows: await getStops(q) };
    case 'positions':
      return { kind, rows: await getPositions(q) };
    case 'logs':
      return { kind, rows: await getLogs(q) };
  }
}

function construirTabla(datos: Datos, verCrudo: boolean): Tabla {
  switch (datos.kind) {
    case 'summary':
      return {
        truncada: false,
        cabecera: [
          { label: 'Patente' },
          { label: 'Distancia', num: true },
          { label: 'Vel. media', num: true },
          { label: 'Vel. máxima', num: true },
          { label: 'En movimiento', num: true },
          { label: 'Detenido', num: true },
          { label: 'Recorridos', num: true },
          { label: 'Detenciones', num: true },
          { label: 'Puntos', num: true },
        ],
        filas: datos.rows.map((r) => ({
          key: r.truck_id,
          celdas: [
            <b key="p">{r.plate}</b>,
            distancia(r.distance_m),
            velocidad(r.avg_speed_kmh),
            velocidad(r.max_speed_kmh),
            duracion(r.moving_s),
            duracion(r.stopped_s),
            r.drives,
            r.stops,
            r.points,
          ],
        })),
      };
    case 'drives':
      return {
        truncada: false,
        cabecera: [
          { label: 'Patente' },
          { label: 'Inicio' },
          { label: 'Fin' },
          { label: 'Duración', num: true },
          { label: 'Distancia', num: true },
          { label: 'Vel. media', num: true },
          { label: 'Vel. máxima', num: true },
          { label: 'Desde', ancho: true },
          { label: 'Hasta', ancho: true },
        ],
        filas: datos.rows.map((r) => ({
          key: `${r.truck_id}-${r.start_at}`,
          celdas: [
            <b key="p">{r.plate}</b>,
            fecha(r.start_at),
            fecha(r.end_at),
            duracion(r.duration_s),
            distancia(r.distance_m),
            velocidad(r.avg_speed_kmh),
            velocidad(r.max_speed_kmh),
            coordenada(r.start_lat, r.start_long),
            coordenada(r.end_lat, r.end_long),
          ],
        })),
      };
    case 'stops':
      return {
        truncada: false,
        cabecera: [
          { label: 'Patente' },
          { label: 'Inicio' },
          { label: 'Fin' },
          { label: 'Duración', num: true },
          { label: 'Ubicación', ancho: true },
        ],
        filas: datos.rows.map((r) => ({
          key: `${r.truck_id}-${r.start_at}`,
          celdas: [
            <b key="p">{r.plate}</b>,
            fecha(r.start_at),
            fecha(r.end_at),
            duracion(r.duration_s),
            coordenada(r.lat, r.long),
          ],
        })),
      };
    case 'positions':
      return {
        truncada: datos.rows.truncated,
        cabecera: [
          { label: 'Fecha' },
          { label: 'Patente' },
          { label: 'Ubicación', ancho: true },
          { label: 'Velocidad', num: true },
          { label: 'Rumbo', num: true },
        ],
        filas: datos.rows.items.map((r) => ({
          key: r.id,
          celdas: [
            fecha(r.recorded_at),
            <b key="p">{r.plate}</b>,
            coordenada(r.lat, r.long),
            velocidad(r.speed),
            `${Math.round(r.heading)}°`,
          ],
        })),
      };
    case 'logs':
      return {
        truncada: datos.rows.truncated,
        cabecera: [
          { label: 'Fecha' },
          { label: 'Equipo' },
          { label: 'Patente' },
          { label: 'Resultado' },
          ...(verCrudo ? [{ label: 'Datos', ancho: true, crudo: true }] : []),
        ],
        filas: datos.rows.items.map((r, i) => ({
          key: `${r.at}-${r.device}-${i}`,
          celdas: [
            fecha(r.at),
            r.device,
            r.plate ?? '—',
            <span className="estado" key="r">
              <StateIcon kind={r.result === 'accepted' ? 'ok' : 'alert'} />
              {r.result === 'accepted' ? 'Aceptado' : (MOTIVOS[r.reason ?? ''] ?? r.reason)}
            </span>,
            ...(verCrudo
              ? [
                  <code className="rep-data" key="d" title={r.data}>
                    {r.data}
                  </code>,
                ]
              : []),
          ],
        })),
      };
  }
}

/* Hoja nativa con archivos: sólo en contexto seguro (https o localhost). */
function puedeCompartirArchivos(): boolean {
  const prueba = new File([''], 'reporte.csv', { type: 'text/csv' });
  return Boolean(navigator.canShare?.({ files: [prueba] }));
}

export function useReports() {
  const { role } = useDashboard();
  const [kind, setKind] = useState<ReportKind>('summary');
  const [camiones, setCamiones] = useState<Truck[]>([]);
  const [truckId, setTruckId] = useState('');
  const [periodo, setPeriodo] = useState<Periodo>('hoy');
  const [desde, setDesde] = useState(() => aValorLocal(new Date(Date.now() - 86_400_000)));
  const [hasta, setHasta] = useState(() => aValorLocal(new Date()));
  const [recarga, setRecarga] = useState(0);
  // La respuesta lleva la clave del pedido que la originó: mientras no coincida
  // con el pedido actual se está cargando, sin tocar estado dentro del efecto.
  const [respuesta, setRespuesta] = useState<{ clave: string; datos?: Datos; error?: string } | null>(null);
  const [errorDescarga, setErrorDescarga] = useState('');
  const [bajando, setBajando] = useState(false);
  const [compartiendo, setCompartiendo] = useState(false);
  // El aviso es de la consulta que lo originó: al cambiar un filtro desaparece.
  const [avisoDe, setAvisoDe] = useState({ clave: '', texto: '' });
  // El CSV ya pedido, para compartirlo en el toque siguiente sin volver a pedirlo.
  const preparado = useRef<{ clave: string; file: File } | null>(null);

  useEffect(() => {
    let cancelado = false;
    listTrucks()
      .then((lista) => !cancelado && setCamiones(lista))
      .catch(() => undefined); // sin la lista queda «Todos los camiones»
    return () => {
      cancelado = true;
    };
  }, []);

  const consulta = useMemo<ReportQuery | null>(() => {
    // `recarga` fuerza una consulta nueva con «Hoy», que depende de la hora.
    void recarga;
    const rango = rangoDe(periodo, desde, hasta);
    if (!rango) return null;
    return {
      truckId: truckId ? Number(truckId) : undefined,
      from: rango.from.toISOString(),
      to: rango.to.toISOString(),
    };
  }, [periodo, desde, hasta, truckId, recarga]);

  const clave = consulta ? JSON.stringify([kind, consulta]) : '';

  useEffect(() => {
    if (!consulta) return; // el aviso sale de `errorRango`, derivado al dibujar
    let cancelado = false;
    pedir(kind, consulta)
      .then((datos) => !cancelado && setRespuesta({ clave, datos }))
      .catch((fallo: unknown) => {
        if (cancelado) return;
        const error = fallo instanceof ApiError ? fallo.message : 'No se pudo cargar el reporte.';
        setRespuesta({ clave, error });
      });
    return () => {
      cancelado = true;
    };
  }, [kind, consulta, clave]);

  const vigente = respuesta?.clave === clave ? respuesta : null;
  const cargando = Boolean(consulta) && !vigente;
  const errorCarga = vigente?.error ?? errorDescarga;
  const errorRango = consulta ? '' : 'Elegí la fecha de inicio y la de fin.';
  const error = errorRango || errorCarga;
  const tabla = vigente?.datos ? construirTabla(vigente.datos, role === 'platform_admin') : null;
  const actual = REPORTES.find((r) => r.kind === kind);

  const descargar = async () => {
    if (!consulta) return;
    setBajando(true);
    setErrorDescarga('');
    try {
      await downloadReport(kind, consulta);
    } catch (fallo) {
      setErrorDescarga(fallo instanceof ApiError ? fallo.message : 'No se pudo descargar el reporte.');
    } finally {
      setBajando(false);
    }
  };

  /* Manda el CSV por la app que elija la persona; no publica ningún enlace. */
  const compartir = async () => {
    if (!consulta) return;
    setCompartiendo(true);
    setErrorDescarga('');
    setAvisoDe({ clave, texto: '' });
    try {
      const file =
        preparado.current?.clave === clave
          ? preparado.current.file
          : await fetchReportCsv(kind, consulta);
      if (!puedeCompartirArchivos()) {
        saveFile(file); // sin hoja nativa, «Compartir» descarga
        return;
      }
      preparado.current = { clave, file };
      await navigator.share({ files: [file], title: `Reporte ${actual?.label ?? ''}`.trim() });
      preparado.current = null;
    } catch (fallo) {
      const nombre = fallo instanceof DOMException ? fallo.name : '';
      if (nombre === 'AbortError') return; // cerrar la hoja no es un error
      if (nombre === 'NotAllowedError' && preparado.current) {
        // Pedir el CSV tardó y el navegador ya no cuenta el toque.
        setAvisoDe({ clave, texto: 'El reporte está listo: tocá compartir otra vez.' });
        return;
      }
      preparado.current = null;
      setErrorDescarga(fallo instanceof ApiError ? fallo.message : 'No se pudo compartir el reporte.');
    } finally {
      setCompartiendo(false);
    }
  };

  return {
    compartir,
    compartiendo,
    aviso: avisoDe.clave === clave ? avisoDe.texto : '',
    puedeCompartir: !compartiendo && Boolean(consulta) && Boolean(tabla?.filas.length),
    kind,
    setKind,
    actual,
    camiones,
    truckId,
    setTruckId,
    periodo,
    setPeriodo,
    desde,
    setDesde,
    hasta,
    setHasta,
    actualizar: () => setRecarga((n) => n + 1),
    tabla,
    cargando,
    error,
    bajando,
    puedeDescargar: !bajando && Boolean(consulta) && Boolean(tabla?.filas.length),
    descargar,
  };
}
