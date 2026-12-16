import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { ApiError } from '../api/client';
import {
  downloadReport,
  getDrives,
  getLogs,
  getPositions,
  getStops,
  getSummary,
  type ReportKind,
  type ReportQuery,
} from '../api/reports';
import { listTrucks } from '../api/trucks';
import type { Truck } from '../api/types';
import { DateTimePicker } from '../components/DateTimePicker';
import { Select } from '../components/Select';
import { StateIcon } from '../components/StateIcon';
import {
  MOTIVOS,
  PERIODOS,
  aValorLocal,
  coordenada,
  distancia,
  duracion,
  fecha,
  rangoDe,
  velocidad,
  type Periodo,
} from '../lib/reportes';

/*
 * Reportes: lo que ya guarda la ingesta, listado y descargable. Un solo
 * componente para los cinco reportes: cada uno sólo aporta sus columnas
 * (`construirTabla`). Nada de polling: es historia, se consulta al cambiar un
 * filtro o al pedir «Actualizar».
 */
const REPORTES: { kind: ReportKind; label: string; ayuda: string }[] = [
  { kind: 'summary', label: 'Resumen', ayuda: 'Distancia, tiempos y velocidades por camión.' },
  { kind: 'drives', label: 'Recorridos', ayuda: 'Tramos en movimiento de cada camión.' },
  { kind: 'stops', label: 'Detenciones', ayuda: 'Lugares donde el camión estuvo detenido.' },
  { kind: 'positions', label: 'Posiciones', ayuda: 'Cada punto medido, del más nuevo al más viejo.' },
  { kind: 'logs', label: 'Registros', ayuda: 'Lo que enviaron los equipos, aceptado o rechazado.' },
];

interface Tabla {
  cabecera: { label: string; num?: boolean }[];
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

function construirTabla(datos: Datos): Tabla {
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
          { label: 'Desde' },
          { label: 'Hasta' },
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
          { label: 'Ubicación' },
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
          { label: 'Ubicación' },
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
          { label: 'Datos' },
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
            <code className="rep-data" key="d" title={r.data}>
              {r.data}
            </code>,
          ],
        })),
      };
  }
}

export default function ReportsPage() {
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
  const error = vigente?.error ?? errorDescarga;
  const errorRango = consulta ? '' : 'Elegí la fecha de inicio y la de fin.';
  const tabla = vigente?.datos ? construirTabla(vigente.datos) : null;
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

  return (
    <div className="section-page reports-page">
      <div className="card fleetcard">
        <div className="card-h">
          <h3>Reportes</h3>
          {tabla && <span className="tag">{tabla.filas.length} filas</span>}
        </div>

        <div className="chips" role="tablist" aria-label="Tipo de reporte">
          {REPORTES.map((r) => (
            <button
              key={r.kind}
              role="tab"
              className="chip"
              aria-pressed={kind === r.kind}
              aria-selected={kind === r.kind}
              onClick={() => setKind(r.kind)}
            >
              {r.label}
            </button>
          ))}
        </div>
        <p className="hint rep-help">{actual?.ayuda}</p>

        <div className="rep-filtros">
          <div className="field">
            <span>Camión</span>
            <Select
              value={truckId}
              onChange={setTruckId}
              label="Camión"
              opciones={[
                { value: '', label: 'Todos los camiones' },
                ...camiones.map((t) => ({ value: String(t.id), label: t.plate })),
              ]}
            />
          </div>
          <div className="field">
            <span>Período</span>
            <div className="chips rep-periodos">
              {PERIODOS.map((p) => (
                <button
                  key={p.value}
                  className="chip"
                  aria-pressed={periodo === p.value}
                  onClick={() => setPeriodo(p.value)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          {periodo === 'custom' && (
            <>
              <div className="field">
                <span>Desde</span>
                <DateTimePicker value={desde} onChange={setDesde} label="Desde" />
              </div>
              <div className="field">
                <span>Hasta</span>
                <DateTimePicker value={hasta} onChange={setHasta} label="Hasta" min={desde} />
              </div>
            </>
          )}
          <div className="rep-acciones">
            <button
              type="button"
              className="btn-secondary btn-icono"
              onClick={() => setRecarga((n) => n + 1)}
              title="Actualizar"
              aria-label="Actualizar"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M20 12a8 8 0 1 1-2.6-5.9M20 4v5h-5" />
              </svg>
            </button>
            <button
              type="button"
              className="btn-primary btn-icono"
              onClick={descargar}
              disabled={bajando || !consulta || !tabla?.filas.length}
              title={bajando ? 'Descargando…' : 'Descargar CSV'}
              aria-label={bajando ? 'Descargando…' : 'Descargar CSV'}
              aria-busy={bajando}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19h14" />
              </svg>
            </button>
          </div>
        </div>

        {(errorRango || error) && (
          <p className="rep-error" role="alert">
            {errorRango || error}
          </p>
        )}
        {tabla?.truncada && (
          <p className="hint">Hay más filas de las que se muestran: acotá el período o el camión.</p>
        )}

        <div className="fleet-wrap" aria-busy={cargando}>
          <table className="fleet-table rep-table">
            <thead>
              <tr>
                {tabla?.cabecera.map((c) => (
                  <th key={c.label} className={c.num ? 'num' : undefined}>
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {cargando && (
                <tr>
                  <td className="empty">Cargando…</td>
                </tr>
              )}
              {tabla && !tabla.filas.length && !cargando && (
                <tr>
                  <td className="empty" colSpan={tabla.cabecera.length}>
                    No hay datos en este período.
                  </td>
                </tr>
              )}
              {tabla?.filas.map((fila) => (
                <tr key={fila.key}>
                  {fila.celdas.map((celda, i) => (
                    <td key={i} className={tabla.cabecera[i]?.num ? 'num' : undefined}>
                      {celda}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
