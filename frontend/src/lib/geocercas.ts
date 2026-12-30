/* Reglas y textos de las geocercas, sin React ni Leaflet. */
import type { Geofence, GeofenceEvent } from '../api/types';

/* Los mismos topes que `source/models/geofence.py`. */
export const RADIO_MIN = 150;
export const RADIO_MAX = 5000;
/** Recorrido del control deslizante. */
export const PASOS = 1000;

/* Por debajo de esto la demora es la de confirmar la salida, no falta de señal. */
const DEMORA_MS = 5 * 60_000;

export function acotarRadio(metros: number): number {
  return Math.min(RADIO_MAX, Math.max(RADIO_MIN, Math.round(metros)));
}

/** Redondeo del radio al arrastrar: nadie busca 387 m. */
export function redondearRadio(metros: number): number {
  const paso = metros < 500 ? 5 : 10;
  return acotarRadio(Math.round(metros / paso) * paso);
}

/*
 * El control avanza en proporción, no en metros: la mitad del recorrido son unos
 * 870 m. Con una escala pareja, los radios más usados quedarían en el primer 10%.
 */
export function radioDePaso(paso: number): number {
  return redondearRadio(RADIO_MIN * (RADIO_MAX / RADIO_MIN) ** (paso / PASOS));
}

export function pasoDeRadio(metros: number): number {
  const proporcion = Math.log(acotarRadio(metros) / RADIO_MIN) / Math.log(RADIO_MAX / RADIO_MIN);
  return Math.round(proporcion * PASOS);
}

export function textoRadio(metros: number): string {
  return metros < 1000 ? `${metros} m` : `${String(metros / 1000).replace('.', ',')} km`;
}

/** `22:00:00` → `22:00`. */
export function horaCorta(hora: string): string {
  return hora.slice(0, 5);
}

export function resumenAlertas(
  zona: Pick<Geofence, 'alert_on_exit' | 'alert_on_enter' | 'alert_from' | 'alert_to'>,
): string {
  if (!zona.alert_on_exit && !zona.alert_on_enter) return 'Sin alertas, sólo guarda movimientos';
  const cuando =
    zona.alert_on_exit && zona.alert_on_enter
      ? 'si entra o sale'
      : zona.alert_on_exit
        ? 'si sale'
        : 'si entra';
  const horario =
    zona.alert_from && zona.alert_to
      ? `de ${horaCorta(zona.alert_from)} a ${horaCorta(zona.alert_to)}`
      : 'todo el día';
  return `Alerta ${cuando}, ${horario}`;
}

/** Por qué el movimiento quedó marcado, con el horario que regía entonces. */
export function motivoAlerta(evento: GeofenceEvent): string {
  const salida = evento.kind === 'exit';
  return evento.geofence_alert_from && evento.geofence_alert_to
    ? `${salida ? 'salió' : 'entró'} entre las ${horaCorta(evento.geofence_alert_from)} y las ${horaCorta(evento.geofence_alert_to)}`
    : salida
      ? 'salió de la zona'
      : 'entró a la zona';
}

export function llegoTarde(evento: GeofenceEvent): boolean {
  return Date.parse(evento.detected_at) - Date.parse(evento.occurred_at) > DEMORA_MS;
}

export function horaDe(fecha: string): string {
  return new Date(fecha).toLocaleTimeString('es-AR', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

/** «Hoy», «Ayer» o «vie 26 dic». */
export function diaDe(fecha: string, ahora = new Date()): string {
  const dia = new Date(fecha);
  const inicio = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const dias = Math.round((inicio(ahora) - inicio(dia)) / 86_400_000);
  if (dias === 0) return 'Hoy';
  if (dias === 1) return 'Ayer';
  return dia
    .toLocaleDateString('es-AR', { weekday: 'short', day: 'numeric', month: 'short' })
    .replace(/[.,]/g, '');
}
