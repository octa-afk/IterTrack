import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError, clearToken } from '../api/client';
import { getConfig } from '../api/config';
import { googleStatus, startGoogleLink, unlinkGoogle } from '../api/google';
import type { GoogleStatus } from '../api/types';
import { errorAlVincular, GOOGLE_DESVINCULADO } from '../lib/google';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';
import { ConfirmDialog } from './ConfirmDialog';
import { GoogleButton } from './GoogleButton';
import { Toast } from './Toast';

/*
 * «Google»: vincular una cuenta para entrar sin contraseña, ver cuál está
 * vinculada y desvincularla. Sólo aparece si el despliegue lo tiene encendido.
 * La comparten Ajustes de escritorio y la pantalla móvil.
 */
export function GoogleSection({ cardClass }: { cardClass: string }) {
  const [habilitado, setHabilitado] = useState(false);

  useEffect(() => {
    let vigente = true;
    getConfig()
      .then(({ google }) => {
        if (vigente && google?.enabled) setHabilitado(true);
      })
      .catch(() => {
        /* sin configuración no se ofrece la tarjeta */
      });
    return () => {
      vigente = false;
    };
  }, []);

  return habilitado ? <Google cardClass={cardClass} /> : null;
}

type Estado =
  | { tipo: 'cargando' }
  | ({ tipo: 'listo' } & GoogleStatus)
  | { tipo: 'error'; mensaje: string };

function Google({ cardClass }: { cardClass: string }) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  // Con qué código volvió de Google, si viene de ahí.
  const [codigo] = useState(() => params.get('google'));
  const [estado, setEstado] = useState<Estado>({ tipo: 'cargando' });
  const [intento, setIntento] = useState(0);
  const [error, setError] = useState(() => errorAlVincular(codigo));
  const [aviso, setAviso] = useState('');
  const [enviando, setEnviando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);

  /* La ventana de vinculación pide la contraseña; sus errores van adentro. */
  const [abierta, setAbierta] = useState(false);
  const [clave, setClave] = useState('');
  const [errorClave, setErrorClave] = useState('');
  const ventana = useRef<HTMLDialogElement>(null);
  const abrir = useRef<HTMLButtonElement>(null);
  const idVentana = useId();

  useCerrarConAtras(abierta, () => {
    if (!enviando) ventana.current?.close();
  });

  const sesionVencida = (fallo: unknown): boolean => {
    if (!(fallo instanceof ApiError) || fallo.status !== 401) return false;
    clearToken();
    navigate('/');
    return true;
  };

  useEffect(() => {
    if (codigo === null) return;
    setParams({}, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [codigo]);

  useEffect(() => {
    let vigente = true;
    googleStatus()
      .then((datos) => {
        if (!vigente) return;
        setEstado({ tipo: 'listo', ...datos });
        // El éxito sólo se anuncia si el servidor lo confirma.
        if (codigo === 'ok' && datos.linked) setAviso('Vinculaste tu cuenta de Google.');
      })
      .catch((fallo: unknown) => {
        if (!vigente || sesionVencida(fallo)) return;
        setEstado({
          tipo: 'error',
          mensaje: fallo instanceof ApiError ? fallo.message : 'No se pudo consultar Google',
        });
      });
    return () => {
      vigente = false;
    };
    // `sesionVencida` y `codigo` no cambian lo que se pide.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intento]);

  // Volver con «Atrás» desde Google puede restaurar la página tal como quedó.
  useEffect(() => {
    const restaurada = (e: PageTransitionEvent) => {
      if (!e.persisted) return;
      setEnviando(false);
      ventana.current?.close();
    };
    window.addEventListener('pageshow', restaurada);
    return () => window.removeEventListener('pageshow', restaurada);
  }, []);

  const abrirVentana = () => {
    setError('');
    setAviso('');
    ventana.current?.showModal();
    setAbierta(true);
  };
  const alCerrar = () => {
    setAbierta(false);
    setClave('');
    setErrorClave('');
    abrir.current?.focus();
  };

  const vincular = async (e: FormEvent) => {
    e.preventDefault();
    setErrorClave('');
    setEnviando(true);
    try {
      const { url } = await startGoogleLink(clave);
      // La ventana queda como está hasta que el navegador sale de la app.
      window.location.assign(url);
    } catch (fallo) {
      setEnviando(false);
      if (sesionVencida(fallo)) return;
      setErrorClave(fallo instanceof ApiError ? fallo.message : 'No se pudo vincular Google');
    }
  };

  const desvincular = async () => {
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      // Un 404 es que ya no estaba vinculada: el resultado es el mismo.
      await unlinkGoogle().catch((fallo: unknown) => {
        if (!(fallo instanceof ApiError) || fallo.status !== 404) throw fallo;
      });
      setEstado({ tipo: 'listo', linked: false, email: null });
      window.dispatchEvent(new Event(GOOGLE_DESVINCULADO));
      setAviso('Desvinculaste Google.');
    } catch (fallo) {
      if (sesionVencida(fallo)) return;
      setError(fallo instanceof ApiError ? fallo.message : 'No se pudo desvincular Google');
    } finally {
      setEnviando(false);
      setConfirmando(false);
    }
  };

  return (
    <>
      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <div className={cardClass}>
        <div className="card-h">
          <h3>Google</h3>
        </div>
        <div className="trip-form">
          {estado.tipo === 'cargando' && (
            <span className="hint" role="status">
              Consultando…
            </span>
          )}
          {estado.tipo === 'error' && (
            <>
              <span className="hint" role="alert">
                {estado.mensaje}
              </span>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setEstado({ tipo: 'cargando' });
                  setIntento((n) => n + 1);
                }}
              >
                Reintentar
              </button>
            </>
          )}
          {estado.tipo === 'listo' && estado.linked && (
            <>
              <span className="hint google-cuenta">
                {estado.email ? (
                  <>
                    Vinculada con <bdi>{estado.email}</bdi>. Podés entrar con Google.
                  </>
                ) : (
                  'Tenés una cuenta de Google vinculada.'
                )}
              </span>
              <button
                type="button"
                className="btn-secondary"
                disabled={enviando}
                onClick={() => setConfirmando(true)}
              >
                Desvincular Google
              </button>
            </>
          )}
          {estado.tipo === 'listo' && !estado.linked && (
            <span className="hint">
              Vinculá tu cuenta de Google para entrar sin escribir la contraseña.
            </span>
          )}
          {estado.tipo === 'listo' && !estado.linked && (
            <button
              ref={abrir}
              type="button"
              className="btn-secondary"
              aria-haspopup="dialog"
              onClick={abrirVentana}
            >
              Vincular Google
            </button>
          )}
        </div>

        <dialog
          ref={ventana}
          className="clave-dialogo"
          aria-labelledby={idVentana}
          onClose={alCerrar}
          onCancel={(e) => {
            if (enviando) e.preventDefault();
          }}
        >
          <div className="clave-cabecera">
            <h3 id={idVentana}>Vincular Google</h3>
            <button
              type="button"
              className="clave-cerrar"
              aria-label="Cerrar"
              disabled={enviando}
              onClick={() => ventana.current?.close()}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          </div>
          <form className="trip-form" onSubmit={vincular}>
            <span className="hint">
              Quien use esa cuenta de Google va a poder entrar a la tuya. Confirmá tu contraseña
              para seguir.
            </span>
            <label className="field">
              <span>Contraseña actual</span>
              <input
                type="password"
                value={clave}
                onChange={(e) => setClave(e.target.value)}
                autoComplete="current-password"
                required
              />
            </label>
            {errorClave && (
              <p className="clave-error" role="alert">
                {errorClave}
              </p>
            )}
            <GoogleButton type="submit" disabled={enviando} />
          </form>
        </dialog>
      </div>

      <ConfirmDialog
        abierto={confirmando}
        titulo="¿Desvincular Google?"
        accion="Desvincular"
        ocupado={enviando}
        onConfirmar={() => void desvincular()}
        onCancelar={() => setConfirmando(false)}
      >
        Vas a seguir entrando con tu usuario y contraseña. Para usar Google de nuevo tenés que
        vincularlo otra vez.
      </ConfirmDialog>
    </>
  );
}
