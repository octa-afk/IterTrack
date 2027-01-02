import type { ReactNode } from 'react';
import { useOutletContext } from 'react-router-dom';
import type { MobileOutletContext } from './context';
import { Icon } from './icons';

/*
 * Piezas comunes de las pantallas móviles sin mapa: cabecera, grupo de filas y
 * pie con la acción principal. Estilos en `styles/movil.css`.
 */

/** Cabecera de una sección: menú y acciones siempre a mano, y el título grande debajo. */
export function Cabecera({
  titulo,
  cuenta,
  acciones,
}: {
  titulo: string;
  cuenta?: string;
  acciones?: ReactNode;
}) {
  const { openDrawer } = useOutletContext<MobileOutletContext>();
  return (
    <>
      <div className="m-cab">
        <button className="m-btn-round" type="button" onClick={openDrawer} aria-label="Abrir menú">
          <Icon name="menu" />
        </button>
        {acciones && <div className="m-cab__acciones">{acciones}</div>}
      </div>
      <header className="m-titulo">
        <h1>{titulo}</h1>
        {cuenta && <span role="status">{cuenta}</span>}
      </header>
    </>
  );
}

/** Cabecera de un detalle o formulario: volver, título corto y qué es. */
export function CabeceraDetalle({
  titulo,
  sub,
  volver,
  etiquetaVolver,
  acciones,
}: {
  titulo: string;
  sub?: ReactNode;
  volver: () => void;
  etiquetaVolver: string;
  acciones?: ReactNode;
}) {
  return (
    <header className="m-cab">
      <button className="m-btn-round" type="button" onClick={volver} aria-label={etiquetaVolver}>
        <Icon name="back" />
      </button>
      <div className="m-cab__texto">
        <h1>{titulo}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {acciones && <div className="m-cab__acciones">{acciones}</div>}
    </header>
  );
}

export function Grupo({ titulo, children }: { titulo?: string; children: ReactNode }) {
  return (
    <section className="m-grupo">
      {titulo && <h2>{titulo}</h2>}
      <div className="m-grupo__caja">{children}</div>
    </section>
  );
}

export function Fila({
  icono,
  titulo,
  sub,
  valor,
  onClick,
}: {
  icono?: ReactNode;
  titulo: ReactNode;
  sub?: ReactNode;
  valor?: ReactNode;
  onClick: () => void;
}) {
  return (
    <button className="m-fila" type="button" onClick={onClick}>
      {icono}
      <span className="m-fila__texto">
        <b>{titulo}</b>
        {sub && <span>{sub}</span>}
      </span>
      {valor && <span className="m-fila__valor">{valor}</span>}
      <Icon name="chevronRight" size={18} />
    </button>
  );
}

/** Lo que se ve mientras llega una lista. */
export function FilasEspera({ filas = 4 }: { filas?: number }) {
  return (
    <div className="m-grupo" role="status" aria-label="Cargando…">
      <div className="m-grupo__caja" aria-hidden="true">
        {Array.from({ length: filas }, (_, i) => (
          <div className="m-fila" key={i}>
            <span className="m-fila__texto">
              <span className="hueso" style={{ width: `${38 + (i % 3) * 10}%` }} />
              <span className="hueso" style={{ width: `${62 - (i % 2) * 14}%` }} />
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Acción principal, abajo y al alcance del pulgar. */
export function Pie({ children }: { children: ReactNode }) {
  return <footer className="m-pie">{children}</footer>;
}

export function Buscador({
  valor,
  onCambiar,
  texto,
  children,
}: {
  valor: string;
  onCambiar: (valor: string) => void;
  texto: string;
  children?: ReactNode;
}) {
  return (
    <div className="m-buscar" role="search">
      <label>
        <Icon name="search" size={20} />
        <input
          type="search"
          enterKeyHint="search"
          aria-label={`Buscar ${texto.toLowerCase()}`}
          placeholder={texto}
          value={valor}
          onChange={(e) => onCambiar(e.target.value)}
        />
      </label>
      {children}
    </div>
  );
}
