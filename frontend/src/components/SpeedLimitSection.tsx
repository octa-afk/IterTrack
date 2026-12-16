import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, clearToken } from '../api/client';
import { useDashboard } from '../state/useDashboard';
import { Toast } from './Toast';

/*
 * «Velocidad máxima»: sobre este valor el camión se marca en alerta. Sólo para
 * el administrador de la organización.
 */
export function SpeedLimitSection({ cardClass }: { cardClass: string }) {
  const { role } = useDashboard();
  return role === 'org_admin' ? <VelocidadMaxima cardClass={cardClass} /> : null;
}

function VelocidadMaxima({ cardClass }: { cardClass: string }) {
  const navigate = useNavigate();
  const { speedLimit, saveSpeedLimit } = useDashboard();
  // `null` = sin tocar: el campo sigue al valor de la organización.
  const [borrador, setBorrador] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [enviando, setEnviando] = useState(false);

  const guardar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      await saveSpeedLimit(Number(borrador));
      setBorrador(null);
      setAviso('Velocidad máxima guardada.');
    } catch (fallo) {
      if (fallo instanceof ApiError && fallo.status === 401) {
        clearToken();
        navigate('/');
        return;
      }
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo guardar la velocidad');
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
          <h3>Velocidad máxima</h3>
        </div>
        <form className="trip-form" onSubmit={guardar}>
          <label className="field">
            <span>Kilómetros por hora</span>
            <input
              type="number"
              inputMode="numeric"
              min={20}
              max={160}
              step={1}
              value={borrador ?? String(speedLimit)}
              onChange={(e) => setBorrador(e.target.value)}
              required
            />
          </label>
          <span className="hint">
            Un camión que la supera se marca en alerta. Entre 20 y 160 km/h.
          </span>
          <button type="submit" className="btn-primary" disabled={enviando || borrador === null}>
            Guardar velocidad
          </button>
        </form>
      </div>
    </>
  );
}
