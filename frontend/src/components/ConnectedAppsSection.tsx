import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, clearToken } from '../api/client';
import { getConfig } from '../api/config';
import { disconnectApplication, listApplications } from '../api/oauth';
import type { OAuthApplication } from '../api/types';
import { SESIONES_CERRADAS } from '../lib/sesiones';
import { ConfirmDialog } from './ConfirmDialog';
import { Toast } from './Toast';

/*
 * «Aplicaciones conectadas»: la dirección MCP para pegar en una aplicación de
 * IA y las que ya tienen permiso. Sólo aparece si el despliegue tiene el MCP
 * encendido. La comparten Ajustes de escritorio y la pantalla móvil.
 */
export function ConnectedAppsSection({ cardClass }: { cardClass: string }) {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    let vigente = true;
    getConfig()
      .then(({ mcp }) => {
        if (vigente && mcp?.enabled) setUrl(mcp.url);
      })
      .catch(() => {
        /* sin configuración no se ofrece la tarjeta */
      });
    return () => {
      vigente = false;
    };
  }, []);

  return url ? <Aplicaciones cardClass={cardClass} url={url} /> : null;
}

type Lista =
  | { tipo: 'cargando' }
  | { tipo: 'lista'; apps: OAuthApplication[] }
  /** La cuenta no puede administrarlas (demo, plataforma): se dice por qué. */
  | { tipo: 'prohibido'; mensaje: string }
  | { tipo: 'error'; mensaje: string };

const fecha = (valor: string) => new Date(valor).toLocaleDateString('es-AR');
const fechaHora = (valor: string) =>
  new Date(valor).toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short' });

function Aplicaciones({ cardClass, url }: { cardClass: string; url: string }) {
  const navigate = useNavigate();
  const [lista, setLista] = useState<Lista>({ tipo: 'cargando' });
  const [intento, setIntento] = useState(0);
  const [elegida, setElegida] = useState<OAuthApplication | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const campo = useRef<HTMLInputElement>(null);

  const sesionVencida = (fallo: unknown): boolean => {
    if (!(fallo instanceof ApiError) || fallo.status !== 401) return false;
    clearToken();
    navigate('/');
    return true;
  };

  useEffect(() => {
    let vigente = true;
    listApplications()
      .then((apps) => {
        if (vigente) setLista({ tipo: 'lista', apps });
      })
      .catch((fallo: unknown) => {
        if (!vigente || sesionVencida(fallo)) return;
        if (fallo instanceof ApiError && fallo.status === 403) {
          setLista({ tipo: 'prohibido', mensaje: fallo.message });
        } else {
          setLista({
            tipo: 'error',
            mensaje:
              fallo instanceof ApiError ? fallo.message : 'No se pudieron cargar las aplicaciones',
          });
        }
      });
    return () => {
      vigente = false;
    };
    // `sesionVencida` no cambia lo que se pide.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intento]);

  useEffect(() => {
    const releer = () => setIntento((n) => n + 1);
    window.addEventListener(SESIONES_CERRADAS, releer);
    return () => window.removeEventListener(SESIONES_CERRADAS, releer);
  }, []);

  const copiar = async () => {
    setError('');
    setAviso('');
    try {
      // En HTTP `navigator.clipboard` no existe y esto también lanza.
      await navigator.clipboard.writeText(url);
      setAviso('Dirección copiada.');
    } catch {
      campo.current?.focus();
      campo.current?.select();
      setError('No se pudo copiar sola. La dirección quedó seleccionada: copiala a mano.');
    }
  };

  const quitar = (id: number) =>
    setLista((actual) =>
      actual.tipo === 'lista'
        ? { tipo: 'lista', apps: actual.apps.filter((a) => a.id !== id) }
        : actual,
    );

  const desconectar = async (app: OAuthApplication) => {
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      await disconnectApplication(app.id);
      quitar(app.id);
      setAviso('Aplicación desconectada.');
    } catch (fallo) {
      if (sesionVencida(fallo)) return;
      if (fallo instanceof ApiError && fallo.status === 404) {
        quitar(app.id);
        setAviso('Esa aplicación ya no estaba conectada.');
      } else {
        setError(fallo instanceof ApiError ? fallo.message : 'No se pudo desconectar la aplicación');
      }
    } finally {
      setEnviando(false);
      setElegida(null);
    }
  };

  return (
    <>
      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <div className={cardClass}>
        <div className="card-h">
          <h3>Aplicaciones conectadas</h3>
        </div>
        <div className="trip-form">
          <label className="field">
            <span>Dirección para conectar</span>
            <input ref={campo} value={url} readOnly onFocus={(e) => e.target.select()} />
          </label>
          <button type="button" className="btn-primary" onClick={() => void copiar()}>
            Copiar dirección
          </button>
          <span className="hint">
            Pegala en Claude, Codex u otra aplicación compatible con MCP.
          </span>

          {lista.tipo === 'cargando' && (
            <span className="hint" role="status">
              Cargando aplicaciones…
            </span>
          )}
          {lista.tipo === 'prohibido' && <span className="hint">{lista.mensaje}</span>}
          {lista.tipo === 'error' && (
            <>
              <span className="hint" role="alert">
                {lista.mensaje}
              </span>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setLista({ tipo: 'cargando' });
                  setIntento((n) => n + 1);
                }}
              >
                Reintentar
              </button>
            </>
          )}
          {lista.tipo === 'lista' && lista.apps.length === 0 && (
            <span className="hint">Todavía no conectaste ninguna aplicación.</span>
          )}
          {lista.tipo === 'lista' && lista.apps.length > 0 && (
            <ul className="equipo-lista apps-lista">
              {lista.apps.map((app) => (
                <li key={app.id} className="equipo-fila">
                  <div className="equipo-datos">
                    <b>
                      <bdi>{app.client_name}</bdi>
                    </b>
                    <span>Conectada el {fecha(app.connected_at)}</span>
                    <span>
                      {app.last_used_at
                        ? `Último uso: ${fechaHora(app.last_used_at)}`
                        : 'Todavía sin usar'}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn-secondary"
                    aria-label={`Desconectar ${app.client_name}`}
                    disabled={enviando}
                    onClick={() => setElegida(app)}
                  >
                    Desconectar
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <ConfirmDialog
        abierto={elegida !== null}
        titulo={`¿Desconectar ${elegida?.client_name ?? ''}?`}
        accion="Desconectar"
        ocupado={enviando}
        onCancelar={() => setElegida(null)}
        onConfirmar={() => {
          if (elegida) void desconectar(elegida);
        }}
      >
        Deja de poder consultar tus datos en el acto. Para volver a usarla tenés que conectarla de
        nuevo.
      </ConfirmDialog>
    </>
  );
}
