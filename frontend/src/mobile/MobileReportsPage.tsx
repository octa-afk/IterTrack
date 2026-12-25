import { useState } from 'react';
import { useOutletContext } from 'react-router-dom';
import { DateTimePicker } from '../components/DateTimePicker';
import { IconoActualizar, IconoCompartir, IconoDescargar } from '../components/ReportIcons';
import { Select } from '../components/Select';
import { PERIODOS, type Periodo } from '../lib/reportes';
import { REPORTES, useReports } from '../state/useReports';
import type { MobileOutletContext } from './context';
import { Icon } from './icons';
import { Segmentos } from './Segmentos';

/* Tarjetas que se dibujan de entrada: un reporte puede traer miles de filas. */
const TANDA = 100;

/*
 * Reportes en móvil: misma lógica que escritorio (`useReports`), con una
 * tarjeta por fila en lugar de la tabla. La primera columna hace de título.
 */
export default function MobileReportsPage() {
  const { openDrawer } = useOutletContext<MobileOutletContext>();
  const {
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
    actualizar,
    tabla,
    cargando,
    error,
    bajando,
    puedeDescargar,
    descargar,
    compartir,
    compartiendo,
    puedeCompartir,
    aviso,
  } = useReports();
  /* El tope pertenece a una consulta: al cambiar los filtros vuelve a una tanda. */
  const clave = JSON.stringify([kind, truckId, periodo, desde, hasta]);
  const [tope, setTope] = useState({ clave, n: TANDA });
  const visibles = tope.clave === clave ? tope.n : TANDA;

  return (
    <section className="m-screen m-reportes">
      <header className="m-appbar">
        <button className="m-btn-round" type="button" onClick={openDrawer} aria-label="Abrir menú">
          <Icon name="menu" />
        </button>
        <h1>Reportes</h1>
        {tabla && <span className="m-count">
            {tabla.filas.length} {tabla.filas.length === 1 ? 'fila' : 'filas'}
          </span>}
      </header>

      <Segmentos label="Tipo de reporte" activa={kind}>
        {REPORTES.map((r) => (
          <button
            key={r.kind}
            className="m-chip"
            type="button"
            aria-pressed={kind === r.kind}
            onClick={() => setKind(r.kind)}
          >
            {r.label}
          </button>
        ))}
      </Segmentos>

      <div className="m-list">
        <div className="m-card m-rutas-form">
          <p className="hint">{actual?.ayuda}</p>
          <div className="field">
            <span>Camión</span>
            <Select
              value={truckId}
              onChange={setTruckId}
              label="Camión"
              buscar
              opciones={[
                { value: '', label: 'Todos los camiones' },
                ...camiones.map((t) => ({ value: String(t.id), label: t.plate })),
              ]}
            />
          </div>
          <div className="field">
            <span>Período</span>
            <Select
              value={periodo}
              onChange={(valor) => setPeriodo(valor as Periodo)}
              label="Período"
              opciones={PERIODOS}
            />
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
          <div className="m-reportes__acciones">
            <button
              className="m-btn-soft"
              type="button"
              onClick={actualizar}
              title="Actualizar"
              aria-label="Actualizar"
              aria-busy={cargando}
            >
              <IconoActualizar />
            </button>
            <button
              className="m-btn-soft"
              type="button"
              onClick={compartir}
              disabled={!puedeCompartir}
              title="Compartir"
              aria-label={compartiendo ? 'Preparando para compartir…' : 'Compartir'}
              aria-busy={compartiendo}
            >
              <IconoCompartir />
            </button>
            <button
              className="m-btn-dark"
              type="button"
              onClick={descargar}
              disabled={!puedeDescargar}
              title={bajando ? 'Descargando…' : 'Descargar CSV'}
              aria-label={bajando ? 'Descargando…' : 'Descargar CSV'}
              aria-busy={bajando}
            >
              <IconoDescargar />
            </button>
          </div>
        </div>

        {aviso && (
          <p className="m-aviso" role="status">
            {aviso}
          </p>
        )}
        {error && (
          <p className="m-aviso" role="alert">
            {error}
          </p>
        )}
        {tabla?.truncada && (
          <p className="m-aviso">
            Hay más filas de las que se muestran: acotá el período o el camión.
          </p>
        )}
        {cargando && (
          <p className="m-empty" role="status">
            Cargando…
          </p>
        )}
        {tabla && !tabla.filas.length && !cargando && (
          <p className="m-empty">No hay datos en este período.</p>
        )}

        {tabla?.filas.slice(0, visibles).map((fila) => (
          <article className="m-card" key={fila.key}>
            <div className="m-reportes__titulo">{fila.celdas[0]}</div>
            <dl className="m-reportes__datos">
              {tabla.cabecera.slice(1).map((c, i) =>
                c.crudo ? null : (
                  <div key={c.label} className={c.ancho ? 'm-reportes__ancho' : undefined}>
                    <dt className="m-label">{c.label}</dt>
                    <dd>{fila.celdas[i + 1]}</dd>
                  </div>
                ),
              )}
            </dl>
            {tabla.cabecera.map((c, i) =>
              c.crudo ? (
                <details className="m-reportes__crudo" key={c.label}>
                  <summary>Ver datos</summary>
                  {fila.celdas[i]}
                </details>
              ) : null,
            )}
          </article>
        ))}

        {tabla && tabla.filas.length > visibles && (
          <button
            className="m-btn-soft"
            type="button"
            onClick={() => setTope({ clave, n: visibles + TANDA })}
          >
            Mostrar más ({tabla.filas.length - visibles})
          </button>
        )}
      </div>
    </section>
  );
}
