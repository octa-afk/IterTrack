import { DateTimePicker } from '../components/DateTimePicker';
import { IconoActualizar, IconoDescargar } from '../components/ReportIcons';
import { Select } from '../components/Select';
import { PERIODOS } from '../lib/reportes';
import { REPORTES, useReports } from '../state/useReports';

/*
 * Reportes en escritorio: filtros y tabla. El estado y las columnas viven en
 * `useReports`, compartido con la pantalla móvil.
 */
export default function ReportsPage() {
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
  } = useReports();

  return (
    <div className="section-page reports-page">
      <div className="card marco">
      <div className="marco-hoja">
      <div className="fleetcard">
        <div className="card-h">
          <h3>Reportes</h3>
          {tabla && <span className="tag">{tabla.filas.length} filas</span>}
        </div>

        <div className="pildoras rep-tipos" role="tablist" aria-label="Tipo de reporte">
          {REPORTES.map((r) => (
            <button
              key={r.kind}
              role="tab"
              type="button"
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
              buscar
              opciones={[
                { value: '', label: 'Todos los camiones' },
                ...camiones.map((t) => ({ value: String(t.id), label: t.plate })),
              ]}
            />
          </div>
          <div className="field">
            <span>Período</span>
            <div className="pildoras rep-periodos">
              {PERIODOS.map((p) => (
                <button
                  key={p.value}
                  type="button"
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
              onClick={actualizar}
              title="Actualizar"
              aria-label="Actualizar"
            >
              <IconoActualizar />
            </button>
            <button
              type="button"
              className="btn-primary btn-icono"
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

        {error && (
          <p className="rep-error" role="alert">
            {error}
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
      </div>
    </div>
  );
}
