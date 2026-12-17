import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, clearToken } from '../api/client';
import {
  DEFAULT_IDLE_BELOW_KMH,
  DEFAULT_STALE_AFTER_MIN,
  IDLE_BELOW_RANGE,
  STALE_AFTER_RANGE,
} from '../lib/trucks';
import { useDashboard } from '../state/useDashboard';
import { Toast } from './Toast';

/*
 * «Estados de la flota»: cuándo un camión se marca sin señal y cuándo detenido.
 * Sólo para el administrador de la organización.
 */
export function StatusRulesSection({ cardClass }: { cardClass: string }) {
  const { role } = useDashboard();
  return role === 'org_admin' ? <EstadosFlota cardClass={cardClass} /> : null;
}

function enRango(texto: string, rango: { min: number; max: number }): boolean {
  const n = Number(texto);
  return texto.trim() !== '' && Number.isInteger(n) && n >= rango.min && n <= rango.max;
}

function EstadosFlota({ cardClass }: { cardClass: string }) {
  const navigate = useNavigate();
  const { statusRules, saveStatusRules } = useDashboard();
  // `null` = sin tocar: el campo sigue al valor de la organización.
  const [sinSenal, setSinSenal] = useState<string | null>(null);
  const [detenido, setDetenido] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [enviando, setEnviando] = useState(false);

  const valorSinSenal = sinSenal ?? String(statusRules.staleAfterMin);
  const valorDetenido = detenido ?? String(statusRules.idleBelowKmh);
  const sinSenalOk = enRango(valorSinSenal, STALE_AFTER_RANGE);
  const detenidoOk = enRango(valorDetenido, IDLE_BELOW_RANGE);
  const tocado = sinSenal !== null || detenido !== null;
  const esPorDefecto =
    valorSinSenal === String(DEFAULT_STALE_AFTER_MIN) &&
    valorDetenido === String(DEFAULT_IDLE_BELOW_KMH);

  const guardar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sinSenalOk || !detenidoOk) return;
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      await saveStatusRules({
        staleAfterMin: Number(valorSinSenal),
        idleBelowKmh: Number(valorDetenido),
      });
      setSinSenal(null);
      setDetenido(null);
      setAviso('Estados de la flota guardados.');
    } catch (fallo) {
      if (fallo instanceof ApiError && fallo.status === 401) {
        clearToken();
        navigate('/');
        return;
      }
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudieron guardar los estados');
    } finally {
      setEnviando(false);
    }
  };

  return (
    <>
      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <div className={cardClass}>
        <div className="card-h">
          <h3>Estados de la flota</h3>
        </div>
        <form className="trip-form" onSubmit={guardar} noValidate>
          <label className="field">
            <span>Minutos sin reportar</span>
            <input
              type="number"
              inputMode="numeric"
              min={STALE_AFTER_RANGE.min}
              max={STALE_AFTER_RANGE.max}
              step={1}
              value={valorSinSenal}
              onChange={(e) => setSinSenal(e.target.value)}
              aria-invalid={!sinSenalOk}
              required
            />
          </label>
          <span className="hint">
            Un camión se marca sin señal si no reporta durante este tiempo. Entre{' '}
            {STALE_AFTER_RANGE.min} y {STALE_AFTER_RANGE.max} minutos.
          </span>
          <label className="field">
            <span>Velocidad de detenido (km/h)</span>
            <input
              type="number"
              inputMode="numeric"
              min={IDLE_BELOW_RANGE.min}
              max={IDLE_BELOW_RANGE.max}
              step={1}
              value={valorDetenido}
              onChange={(e) => setDetenido(e.target.value)}
              aria-invalid={!detenidoOk}
              required
            />
          </label>
          <span className="hint">
            Se considera detenido por debajo de esta velocidad. También define cuándo un recorrido
            de Reportes empieza y termina. Entre {IDLE_BELOW_RANGE.min} y {IDLE_BELOW_RANGE.max}{' '}
            km/h.
          </span>
          {tocado && (!sinSenalOk || !detenidoOk) && (
            <p className="clave-error" role="alert">
              Revisá los valores: deben ser números enteros dentro del rango indicado.
            </p>
          )}
          <button
            type="submit"
            className="btn-primary"
            disabled={enviando || !tocado || !sinSenalOk || !detenidoOk}
          >
            Guardar estados
          </button>
          <button
            type="button"
            className="btn-secondary"
            disabled={enviando || esPorDefecto}
            onClick={() => {
              setSinSenal(String(DEFAULT_STALE_AFTER_MIN));
              setDetenido(String(DEFAULT_IDLE_BELOW_KMH));
            }}
          >
            Restaurar valores por defecto
          </button>
        </form>
      </div>
    </>
  );
}
