import { useEffect, useId, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { changePassword, me, updateMe } from '../api/auth';
import { ApiError, clearToken, setToken } from '../api/client';
import { googleStatus } from '../api/google';
import type { UserResponse } from '../api/types';
import { Toast } from './Toast';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';
import { avisarSesionesCerradas } from '../lib/sesiones';
import { GOOGLE_DESVINCULADO } from '../lib/google';

/*
 * «Mi perfil»: datos personales y contraseña. Lo comparten la sección Ajustes
 * de escritorio y la pantalla móvil; cada una aporta la clase de sus tarjetas.
 */
const ROLES: Record<string, string> = {
  platform_admin: 'Administrador de plataforma',
  org_admin: 'Administrador de la organización',
  member: 'Solo lectura',
};

export function ProfileForms({ cardClass }: { cardClass: string }) {
  const navigate = useNavigate();
  const [user, setUser] = useState<UserResponse | null>(null);
  const [nombre, setNombre] = useState('');
  const [email, setEmail] = useState('');
  const [actual, setActual] = useState('');
  const [nueva, setNueva] = useState('');
  const [repetida, setRepetida] = useState('');
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [enviando, setEnviando] = useState(false);
  /* La ventana de contraseña es modal: sus errores van adentro, porque un aviso
     flotante quedaría detrás del velo. */
  const [errorClave, setErrorClave] = useState('');
  const ventana = useRef<HTMLDialogElement>(null);
  const abrir = useRef<HTMLButtonElement>(null);
  const idVentana = useId();
  /* Cambiar la contraseña no desvincula Google: si sigue, se avisa. `null` no
     hay nada que avisar; si no, el email vinculado (o vacío si no se sabe). */
  const [googleSigue, setGoogleSigue] = useState<string | null>(null);

  useEffect(() => {
    const quitar = () => setGoogleSigue(null);
    window.addEventListener(GOOGLE_DESVINCULADO, quitar);
    return () => window.removeEventListener(GOOGLE_DESVINCULADO, quitar);
  }, []);

  const [claveAbierta, setClaveAbierta] = useState(false);
  useCerrarConAtras(claveAbierta, () => {
    if (!enviando) ventana.current?.close();
  });

  const abrirClave = () => {
    setError('');
    setAviso('');
    ventana.current?.showModal();
    setClaveAbierta(true);
  };
  const alCerrarClave = () => {
    setClaveAbierta(false);
    setActual('');
    setNueva('');
    setRepetida('');
    setErrorClave('');
    abrir.current?.focus();
  };

  const fallar = (fallo: unknown, porDefecto: string) => {
    if (fallo instanceof ApiError && fallo.status === 401) {
      clearToken();
      navigate('/');
      return;
    }
    setError(fallo instanceof ApiError ? fallo.message : porDefecto);
  };

  useEffect(() => {
    let vigente = true;
    me()
      .then((datos) => {
        if (!vigente) return;
        setUser(datos);
        setNombre(datos.full_name);
        setEmail(datos.email);
      })
      .catch(() => {
        if (vigente) setError('No se pudo cargar tu perfil');
      });
    return () => {
      vigente = false;
    };
  }, []);

  const cambios = {
    ...(user && nombre.trim() !== user.full_name ? { full_name: nombre.trim() } : {}),
    ...(user && email.trim() !== user.email ? { email: email.trim() } : {}),
  };

  const guardarDatos = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      const datos = await updateMe(cambios);
      setUser(datos);
      setNombre(datos.full_name);
      setEmail(datos.email);
      setAviso('Datos guardados.');
    } catch (fallo) {
      fallar(fallo, 'No se pudieron guardar los datos');
    } finally {
      setEnviando(false);
    }
  };

  const guardarClave = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorClave('');
    if (nueva !== repetida) {
      setErrorClave('Las contraseñas nuevas no coinciden');
      return;
    }
    setEnviando(true);
    try {
      const token = await changePassword(actual, nueva);
      setToken(token.access_token);
      avisarSesionesCerradas();
      ventana.current?.close();
      setAviso('Contraseña actualizada. Cerramos tus otras sesiones.');
      googleStatus()
        .then(({ linked, email }) => setGoogleSigue(linked ? (email ?? '') : null))
        .catch(() => {
          /* apagado (404) o sin red: no hay aviso que dar */
        });
    } catch (fallo) {
      if (fallo instanceof ApiError && fallo.status === 401) {
        clearToken();
        navigate('/');
        return;
      }
      setErrorClave(fallo instanceof ApiError ? fallo.message : 'No se pudo cambiar la contraseña');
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
          <h3>Mi perfil</h3>
        </div>
        {user && (
          <p className="perfil-cuenta">
            {user.username} · {ROLES[user.role] ?? user.role}
          </p>
        )}
        <form className="trip-form" onSubmit={guardarDatos}>
          <label className="field">
            <span>Nombre completo</span>
            <input
              value={nombre}
              onChange={(e) => setNombre(e.target.value)}
              autoComplete="name"
              maxLength={200}
              required
            />
          </label>
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              required
            />
          </label>
          <button
            type="submit"
            className="btn-primary"
            disabled={enviando || !Object.keys(cambios).length}
          >
            Guardar cambios
          </button>
        </form>
      </div>

      <div className={cardClass}>
        <div className="card-h">
          <h3>Contraseña</h3>
        </div>
        <div className="trip-form">
          <button
            ref={abrir}
            type="button"
            className="btn-secondary"
            aria-haspopup="dialog"
            disabled={!user}
            onClick={abrirClave}
          >
            Cambiar contraseña
          </button>
          {googleSigue !== null && (
            <span className="hint google-cuenta" role="status">
              Tu cuenta sigue vinculada con Google
              {googleSigue && (
                <>
                  {' '}
                  (<bdi>{googleSigue}</bdi>)
                </>
              )}
              . Cambiar la contraseña no la desvincula: si no es tu cuenta, desvinculala en la
              tarjeta «Google».
            </span>
          )}
        </div>
        <dialog
          ref={ventana}
          className="clave-dialogo"
          aria-labelledby={idVentana}
          onClose={alCerrarClave}
          onCancel={(e) => {
            if (enviando) e.preventDefault();
          }}
        >
          <div className="clave-cabecera">
            <h3 id={idVentana}>Cambiar contraseña</h3>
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
          <form className="trip-form" onSubmit={guardarClave}>
            {/* Para que el gestor de contraseñas sepa de qué cuenta es. */}
            <input type="text" autoComplete="username" value={user?.username ?? ''} readOnly hidden />
            <label className="field">
              <span>Contraseña actual</span>
              <input
                type="password"
                value={actual}
                onChange={(e) => setActual(e.target.value)}
                autoComplete="current-password"
                required
              />
            </label>
            <label className="field">
              <span>Contraseña nueva</span>
              <input
                type="password"
                value={nueva}
                onChange={(e) => setNueva(e.target.value)}
                autoComplete="new-password"
                minLength={12}
                maxLength={128}
                required
              />
            </label>
            <label className="field">
              <span>Repetí la contraseña nueva</span>
              <input
                type="password"
                value={repetida}
                onChange={(e) => setRepetida(e.target.value)}
                autoComplete="new-password"
                required
              />
            </label>
            <span className="hint">Mínimo 12 caracteres, con al menos una letra y un número.</span>
            {errorClave && (
              <p className="clave-error" role="alert">
                {errorClave}
              </p>
            )}
            <button type="submit" className="btn-primary" disabled={enviando || !user}>
              Cambiar contraseña
            </button>
          </form>
        </dialog>
      </div>
    </>
  );
}
