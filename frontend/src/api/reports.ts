/* Reportes de flota. Contract: source/services/reports.py. */
import { ApiError, apiRequest, authHeaders } from './client';
import type {
  DriveRow,
  LogsReport,
  PositionsReport,
  StopRow,
  SummaryRow,
} from './types';

export type ReportKind = 'positions' | 'drives' | 'stops' | 'summary' | 'logs';

export interface ReportQuery {
  /** Sin camión: todos los de la organización. */
  truckId?: number;
  /** ISO 8601 con zona. */
  from: string;
  to: string;
}

function params(query: ReportQuery, format?: 'csv'): string {
  const out = new URLSearchParams({ from: query.from, to: query.to });
  if (query.truckId !== undefined) out.set('truck_id', String(query.truckId));
  if (format) out.set('format', format);
  return out.toString();
}

const get = <T>(kind: ReportKind, query: ReportQuery): Promise<T> =>
  apiRequest<T>(`/reports/${kind}?${params(query)}`, { cache: 'no-store' });

export const getPositions = (q: ReportQuery) => get<PositionsReport>('positions', q);
export const getDrives = (q: ReportQuery) => get<DriveRow[]>('drives', q);
export const getStops = (q: ReportQuery) => get<StopRow[]>('stops', q);
export const getSummary = (q: ReportQuery) => get<SummaryRow[]>('summary', q);
export const getLogs = (q: ReportQuery) => get<LogsReport>('logs', q);

/**
 * El reporte como archivo CSV. No alcanza con un `<a href>`: el pedido necesita
 * el `Authorization` del usuario, así que se pide con `fetch`.
 */
export async function fetchReportCsv(kind: ReportKind, query: ReportQuery): Promise<File> {
  const res = await fetch(`/reports/${kind}?${params(query, 'csv')}`, {
    headers: authHeaders(),
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === 'string') detail = body.detail;
    } catch {
      /* el cuerpo no era JSON: queda el código HTTP */
    }
    throw new ApiError(res.status, detail);
  }
  const blob = await res.blob();
  const match = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '');
  return new File([blob], match?.[1] ?? `${kind}.csv`, { type: 'text/csv' });
}

export function saveFile(file: File): void {
  const url = URL.createObjectURL(file);
  const link = document.createElement('a');
  link.href = url;
  link.download = file.name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export async function downloadReport(kind: ReportKind, query: ReportQuery): Promise<void> {
  saveFile(await fetchReportCsv(kind, query));
}
