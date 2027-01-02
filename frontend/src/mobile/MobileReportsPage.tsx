import { useState } from 'react';
import { DateTimePicker } from '../components/DateTimePicker';
import { IconoActualizar, IconoCompartir } from '../components/ReportIcons';
import { Select } from '../components/Select';
import { PERIODOS, type Periodo } from '../lib/reportes';
import { REPORTES, useReports } from '../state/useReports';
import { Cabecera, FilasEspera, Grupo, Pie } from './Piezas';
import { Segmentos } from './Segmentos';

/* Tarjetas que se dibujan de entrada: un reporte puede traer miles de filas. */
const TANDA = 100;

/*
 * Reportes en móvil: misma lógica que escritorio (`useReports`), con una
 * tarjeta por fila en lugar de la tabla. La primera columna hace de título.
 */
export default function MobileReportsPage() {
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

  const [filtrosAbiertos, setFiltrosAbiertos] = useState(false);
  const resumenFiltros = [
    camiones.find((t) => String(t.id) === truckId)?.plate ?? 'Todos los camiones',
    PERIODOS.find((p) => p.value === periodo)?.label,
  ].join(' · ');
  /* El resumen muestra lo principal y guarda el resto; los demás, todo a la vista. */
  const plegable = kind === 'summary';

  return (
    <section className="m-screen m-reportes">
      <Cabecera
        titulo="Reportes"
        cuenta={
          tabla
            ? `${tabla.filas.length} ${tabla.filas.length === 1 ? 'fila' : 'filas'}`
            : undefined
        }
        acciones={
          <>
            <button
              className="m-btn-round"
              type="button"
              onClick={actualizar}
              aria-label="Actualizar"
              aria-busy={cargando}
            >
              <IconoActualizar />
            </button>
            <button
              className="m-btn-round"
              type="button"
              onClick={compartir}
              disabled={!puedeCompartir}
              aria-label={compartiendo ? 'Preparando para compartir…' : 'Compartir'}
              aria-busy={compartiendo}
            >
              <IconoCompartir />
            </button>
          </>
        }
      />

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

      <button
        className="m-filtros"
        type="button"
        aria-expanded={filtrosAbiertos}
        aria-controls="m-filtros"
        onClick={() => setFiltrosAbiertos((v) => !v)}
      >
        <span>{resumenFiltros}</span>
        <b>{filtrosAbiertos ? 'Listo' : 'Cambiar'}</b>
      </button>
      {filtrosAbiertos && (
        <div className="m-card m-rutas-form" id="m-filtros">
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
        </div>
      )}
      <p className="m-ayuda">{actual?.ayuda}</p>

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

      {cargando && <FilasEspera />}
      {tabla && !tabla.filas.length && !cargando && (
        <p className="m-empty">No hay datos en este período.</p>
      )}

      {tabla && tabla.filas.length > 0 && (
        <Grupo>
          {tabla.filas.slice(0, visibles).map((fila) => {
            const datos = (
              <>
                <dl className="m-reportes__datos">
                  {tabla.cabecera.slice(1).map((c, i) =>
                    /* La distancia ya está en la fila plegada. */
                    c.crudo || (plegable && i === 0) ? null : (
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
              </>
            );
            return plegable ? (
              <details className="m-reporte" key={fila.key}>
                <summary>
                  <b>{fila.celdas[0]}</b>
                  <span>{fila.celdas[1]}</span>
                </summary>
                {datos}
              </details>
            ) : (
              <article className="m-reporte" key={fila.key}>
                <b>{fila.celdas[0]}</b>
                {datos}
              </article>
            );
          })}
        </Grupo>
      )}

      {tabla && tabla.filas.length > visibles && (
        <button
          className="m-btn-soft"
          type="button"
          onClick={() => setTope({ clave, n: visibles + TANDA })}
        >
          Mostrar más ({tabla.filas.length - visibles})
        </button>
      )}

      <Pie>
        <button
          className="m-pie__btn"
          type="button"
          onClick={descargar}
          disabled={!puedeDescargar}
          aria-busy={bajando}
        >
          {bajando ? 'Descargando…' : 'Descargar CSV'}
        </button>
      </Pie>
    </section>
  );
}
