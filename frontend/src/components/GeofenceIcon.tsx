import type { ReactNode } from 'react';

const TRAZOS: Record<'zona' | 'salida' | 'entrada' | 'alerta', ReactNode> = {
  zona: (
    <>
      <circle cx="12" cy="12" r="9" strokeDasharray="3.5 3" />
      <circle cx="12" cy="12" r="2.4" />
    </>
  ),
  salida: (
    <>
      <path d="M14 4h5a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-5" />
      <path d="M4 12h11M8 8l-4 4 4 4" />
    </>
  ),
  entrada: (
    <>
      <path d="M14 4h5a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-5" />
      <path d="M3 12h11M10 8l4 4-4 4" />
    </>
  ),
  alerta: (
    <>
      <path d="M12 3.5 22 20H2z" />
      <path d="M12 10v4.5M12 17.4v.1" />
    </>
  ),
};

/** El color va sólo en el ícono de alerta (`st-ico`); el motivo se lee en el texto. */
export function GeofenceIcon({ name }: { name: keyof typeof TRAZOS }) {
  return (
    <svg
      className="st-ico geo-ico"
      data-s={name === 'alerta' ? 'alert' : undefined}
      viewBox="0 0 24 24"
      aria-hidden="true"
    >
      {TRAZOS[name]}
    </svg>
  );
}
