import type { ReactNode } from 'react';

/*
 * Panel único de las secciones de escritorio: encabezado, barra de filtros y
 * cuerpo, con una columna opcional a la derecha separada por una línea.
 */
export function Hoja({
  titulo,
  cuenta,
  accion,
  barra,
  lado,
  clase,
  children,
}: {
  titulo: string;
  cuenta?: string;
  accion?: ReactNode;
  barra?: ReactNode;
  lado?: ReactNode;
  clase?: string;
  children: ReactNode;
}) {
  return (
    <div className={`section-page solo${clase ? ` ${clase}` : ''}`}>
      <div className="card hoja">
        <header className="hoja-h">
          <h3>{titulo}</h3>
          {cuenta && <span className="hoja-cuenta">{cuenta}</span>}
          {accion && <div className="hoja-accion">{accion}</div>}
        </header>
        {barra && <div className="hoja-barra">{barra}</div>}
        <div className={lado ? 'hoja-cuerpo con-lado' : 'hoja-cuerpo'}>
          <div className="hoja-principal">{children}</div>
          {lado && <div className="hoja-lado">{lado}</div>}
        </div>
      </div>
    </div>
  );
}
