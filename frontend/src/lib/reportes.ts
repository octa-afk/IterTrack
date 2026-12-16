/* Formato de los reportes: fechas, duraciones, distancias y períodos. */

export type Periodo = 'hoy' | 'ayer' | '7d' | '30d' | 'custom';

export const PERIODOS: { value: Periodo; label: string }[] = [
  { value: 'hoy', label: 'Hoy' },
  { value: 'ayer', label: 'Ayer' },
  { value: '7d', label: '7 días' },
  { value: '30d', label: '30 días' },
  { value: 'custom', label: 'Personalizado' },
];

const DIA_MS = 86_400_000;

function inicioDelDia(fecha: Date): Date {
  return new Date(fecha.getFullYear(), fecha.getMonth(), fecha.getDate());
}

/** `YYYY-MM-DDTHH:mm` en hora local, el valor que usa `DateTimePicker`. */
export function aValorLocal(fecha: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${fecha.getFullYear()}-${p(fecha.getMonth() + 1)}-${p(fecha.getDate())}T${p(fecha.getHours())}:${p(fecha.getMinutes())}`;
}

/** Rango del período elegido. En `custom` salen de los dos campos (hora local). */
export function rangoDe(
  periodo: Periodo,
  desde: string,
  hasta: string,
  ahora: Date = new Date(),
): { from: Date; to: Date } | null {
  switch (periodo) {
    case 'hoy':
      return { from: inicioDelDia(ahora), to: ahora };
    case 'ayer': {
      const hoy = inicioDelDia(ahora);
      return { from: new Date(hoy.getTime() - DIA_MS), to: hoy };
    }
    case '7d':
      return { from: new Date(ahora.getTime() - 7 * DIA_MS), to: ahora };
    case '30d':
      return { from: new Date(ahora.getTime() - 30 * DIA_MS), to: ahora };
    case 'custom': {
      const from = new Date(desde);
      const to = new Date(hasta);
      if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return null;
      return { from, to };
    }
  }
}

export function fecha(iso: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('es-AR', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
}

export function duracion(segundos: number): string {
  const h = Math.floor(segundos / 3600);
  const m = Math.floor((segundos % 3600) / 60);
  const s = segundos % 60;
  if (h > 0) return `${h} h ${String(m).padStart(2, '0')} min`;
  if (m > 0) return `${m} min ${String(s).padStart(2, '0')} s`;
  return `${s} s`;
}

export function distancia(metros: number): string {
  if (metros < 1000) return `${Math.round(metros)} m`;
  return `${(metros / 1000).toLocaleString('es-AR', { maximumFractionDigits: 1 })} km`;
}

export const velocidad = (kmh: number) => `${Math.round(kmh)} km/h`;

export const coordenada = (lat: number, lng: number) => `${lat.toFixed(5)}, ${lng.toFixed(5)}`;

/** Motivos de rechazo de la ingesta, en palabras. */
export const MOTIVOS: Record<string, string> = {
  invalid_point: 'Punto inválido',
  no_assignment: 'Sin camión asignado',
  inactive_truck: 'Camión inactivo',
  no_truck: 'Camión inexistente',
};
