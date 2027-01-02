import { DateTimePicker } from '../components/DateTimePicker';
import { FilasCarga } from '../components/FilasCarga';
import { Hoja } from '../components/Hoja';
import { Pildoras } from '../components/Pildoras';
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
    <Hoja
      clase="reports-page"
      titulo="Reportes"
      cuenta={tabla ? `${tabla.filas.length} filas` : undefined}
      accion={
        <>
          <button type="button" className="hoja-secundario" onClick={actualizar}>
            Actualizar
          </button>
          <button
            type="button"
            className="hoja-primario"
            onClick={descargar}
            disabled={!puedeDescargar}
            aria-busy={bajando}
          >
            {bajando ? 'Descargando…' : 'Descargar CSV'}
          </button>
        </>
      }
      barra={
        <>
        <Pildoras
          etiqueta="Tipo de reporte"
          opciones={REPORTES.map((r) => ({ value: r.kind, label: r.label }))}
          valor={kind}
          onElegir={setKind}
        />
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
            <Pildoras
              etiqueta="Período"
              clase="rep-periodos"
              opciones={PERIODOS}
              valor={periodo}
              onElegir={setPeriodo}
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
        </>
      }
    >
        <p className="hint rep-help">{actual?.ayuda}</p>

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
              {cargando && !tabla?.filas.length && <FilasCarga columnas={tabla?.cabecera.length || 6} />}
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
    </Hoja>
  );
}
