import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { revokeSessions } from '../api/auth';
import { ApiError, clearToken, setToken } from '../api/client';
import { avisarSesionesCerradas } from '../lib/sesiones';
import { ConfirmDialog } from './ConfirmDialog';
import { Toast } from './Toast';

/*
 * «Sesiones»: cierra la sesión en todos los dispositivos menos este. Los tokens
 * no tienen estado, así que el servidor sube una versión y devuelve un token
 * nuevo que se guarda acá para no quedar afuera.
 */
export function SessionsSection({ cardClass }: { cardClass: string }) {
  const navigate = useNavigate();
  const [confirmando, setConfirmando] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');

  const cerrar = async () => {
    setError('');
    setEnviando(true);
    try {
      const token = await revokeSessions();
      setToken(token.access_token);
      avisarSesionesCerradas();
      setConfirmando(false);
      setAviso('Cerraste la sesión en los demás dispositivos.');
    } catch (fallo) {
      if (fallo instanceof ApiError && fallo.status === 401) {
        clearToken();
        navigate('/');
        return;
      }
      setConfirmando(false);
      setError(
        fallo instanceof ApiError ? fallo.message : 'No se pudo cerrar la sesión en los dispositivos',
      );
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
          <h3>Sesiones</h3>
        </div>
        <div className="trip-form">
          <span className="hint">
            Si iniciaste sesión en un dispositivo que ya no usás o que se perdió, cerrá todas las
            sesiones. Vas a seguir conectado en este.
          </span>
          <button
            type="button"
            className="btn-secondary"
            disabled={enviando}
            onClick={() => setConfirmando(true)}
          >
            Cerrar sesión en todos los dispositivos
          </button>
        </div>
      </div>

      <ConfirmDialog
        abierto={confirmando}
        titulo="¿Cerrar sesión en todos los dispositivos?"
        accion="Cerrar sesiones"
        ocupado={enviando}
        onConfirmar={() => void cerrar()}
        onCancelar={() => setConfirmando(false)}
      >
        Se cierra tu sesión en el resto de tus computadoras y teléfonos, y tendrás que volver a
        ingresar con tu contraseña. En este dispositivo seguís conectado. También se desconectan las
        aplicaciones conectadas a tu cuenta.
      </ConfirmDialog>
    </>
  );
}
