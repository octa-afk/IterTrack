import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { BrandLogo } from '../components/BrandLogo';
import { ApiError, clearToken, getToken } from '../api/client';
import { decideConsent, getConsent } from '../api/oauth';
import type { OAuthConsent } from '../api/types';
import { redireccionSegura, rutaDeLogin } from '../lib/redireccion';

/*
 * Permiso para que una aplicación MCP consulte los datos de la organización.
 * Llega desde `GET /oauth/authorize` con `?solicitud=`. Va fuera de los layouts
 * y es la misma en escritorio y en el teléfono, con los estilos del acceso.
 */
type Estado =
  | { tipo: 'cargando' }
  | { tipo: 'consentimiento'; datos: OAuthConsent }
  | { tipo: 'listo'; aprobado: boolean }
  | { tipo: 'vencida' }
  | { tipo: 'prohibido'; mensaje: string }
  | { tipo: 'apagado' }
  | { tipo: 'destino' }
  | { tipo: 'red' };

const SE_PUEDE_VER = [
  'Posiciones de los camiones',
  'Viajes con sus direcciones',
  'Recorridos',
  'Detenciones',
  'Alertas de los equipos',
];

const SIN_CONEXION = 'No pudimos conectar con IterTrack. Revisá tu conexión y probá de nuevo.';

/** `null` = la sesión venció y hay que volver a ingresar. */
function estadoDeFallo(fallo: unknown): Estado | null {
  if (!(fallo instanceof ApiError)) return { tipo: 'red' };
  if (fallo.status === 401) return null;
  if (fallo.status === 400 || fallo.status === 422) return { tipo: 'vencida' };
  if (fallo.status === 403) return { tipo: 'prohibido', mensaje: fallo.message };
  if (fallo.status === 404) return { tipo: 'apagado' };
  return { tipo: 'red' };
}

function Marco({ children }: { children: ReactNode }) {
  return (
    <div className="login-page">
      <header className="lg-header">
        <BrandLogo />
      </header>
      <main className="lg-main lg-main--permiso">
        <div className="lg-card">{children}</div>
      </main>
    </div>
  );
}

export default function AutorizarPage() {
  const [params] = useSearchParams();
  const solicitud = params.get('solicitud');

  if (!solicitud) {
    return (
      <Marco>
        <h1 className="lg-permiso-titulo">El enlace no es válido</h1>
        <p className="lg-permiso-texto">
          Falta la solicitud de conexión. Empezá de nuevo desde la aplicación que querés conectar.
        </p>
      </Marco>
    );
  }
  if (!getToken()) return <Navigate to={rutaDeLogin(solicitud)} replace />;
  // La clave reinicia el estado si cambia la solicitud.
  return <Permiso key={solicitud} solicitud={solicitud} />;
}

function Permiso({ solicitud }: { solicitud: string }) {
  const navigate = useNavigate();
  const [estado, setEstado] = useState<Estado>({ tipo: 'cargando' });
  const [intento, setIntento] = useState(0);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState('');
  const titulo = useRef<HTMLHeadingElement>(null);
  // El estado no se actualiza a tiempo para frenar un doble clic.
  const enCurso = useRef(false);

  const irAlLogin = () => {
    clearToken();
    navigate(rutaDeLogin(solicitud), { replace: true });
  };

  useEffect(() => {
    let vigente = true;
    getConsent(solicitud)
      .then((datos) => {
        if (vigente) setEstado({ tipo: 'consentimiento', datos });
      })
      .catch((fallo: unknown) => {
        if (!vigente) return;
        const siguiente = estadoDeFallo(fallo);
        if (siguiente) setEstado(siguiente);
        else irAlLogin();
      });
    return () => {
      vigente = false;
    };
    // `irAlLogin` sólo depende de la solicitud.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [solicitud, intento]);

  // El foco va al título y no a «Permitir»: un Enter de más no acepta nada.
  useEffect(() => {
    titulo.current?.focus();
  }, [estado.tipo]);

  const reintentar = () => {
    setEstado({ tipo: 'cargando' });
    setIntento((n) => n + 1);
  };

  const decidir = async (aprobar: boolean) => {
    if (enCurso.current) return;
    enCurso.current = true;
    setEnviando(true);
    setError('');
    try {
      const { redirect_to } = await decideConsent(solicitud, aprobar);
      if (!redireccionSegura(redirect_to)) {
        setEstado({ tipo: 'destino' });
        return;
      }
      setEstado({ tipo: 'listo', aprobado: aprobar });
      // Con un esquema propio (`app://…`) esta página queda a la vista.
      window.location.assign(redirect_to);
    } catch (fallo) {
      const siguiente = estadoDeFallo(fallo);
      if (!siguiente) irAlLogin();
      else if (siguiente.tipo === 'red') {
        // La pantalla se conserva para poder reintentar.
        setError(SIN_CONEXION);
        enCurso.current = false;
        setEnviando(false);
      } else setEstado(siguiente);
    }
  };

  const encabezado = (texto: ReactNode) => (
    <h1 ref={titulo} className="lg-permiso-titulo" tabIndex={-1}>
      {texto}
    </h1>
  );

  const otraCuenta = (
    <button type="button" className="lg-otra" disabled={enviando} onClick={irAlLogin}>
      Usar otra cuenta
    </button>
  );

  switch (estado.tipo) {
    case 'cargando':
      return (
        <Marco>
          <p className="lg-permiso-texto" role="status">
            Cargando la solicitud…
          </p>
        </Marco>
      );
    case 'listo':
      return (
        <Marco>
          {encabezado('Listo, ya podés volver a la aplicación')}
          <p className="lg-permiso-texto" role="status">
            {estado.aprobado
              ? 'Podés cerrar esta pestaña.'
              : 'Cancelaste la conexión: no se compartió ningún dato.'}
          </p>
        </Marco>
      );
    case 'vencida':
      return (
        <Marco>
          {encabezado('La solicitud venció')}
          <p className="lg-permiso-texto" role="alert">
            Ya no es válida. Empezá de nuevo desde la aplicación que querés conectar.
          </p>
        </Marco>
      );
    case 'prohibido':
      return (
        <Marco>
          {encabezado('Esta cuenta no puede conectar aplicaciones')}
          <p className="lg-permiso-texto" role="alert">
            {estado.mensaje}
          </p>
          {otraCuenta}
        </Marco>
      );
    case 'apagado':
      return (
        <Marco>
          {encabezado('La conexión de aplicaciones no está disponible')}
          <p className="lg-permiso-texto" role="alert">
            Este servidor de IterTrack no la tiene habilitada.
          </p>
        </Marco>
      );
    case 'destino':
      return (
        <Marco>
          {encabezado('No pudimos volver a la aplicación')}
          <p className="lg-permiso-texto" role="alert">
            La dirección de retorno no es segura y la bloqueamos.
          </p>
        </Marco>
      );
    case 'red':
      return (
        <Marco>
          {encabezado('No pudimos cargar la solicitud')}
          <p className="lg-permiso-texto" role="alert">
            {SIN_CONEXION}
          </p>
          <button type="button" className="lg-btn lg-btn-primary" onClick={reintentar}>
            Reintentar
          </button>
        </Marco>
      );
  }

  // `<bdi>`: los nombres los escribe un tercero y no deben reordenar la frase.
  const { datos } = estado;
  return (
    <Marco>
      {encabezado(
        <>
          <strong>
            <bdi>{datos.client_name}</bdi>
          </strong>{' '}
          quiere consultar los datos de{' '}
          <strong>
            <bdi>{datos.organization}</bdi>
          </strong>{' '}
          en IterTrack.
        </>,
      )}

      <div className="lg-permiso-bloque">
        <p className="lg-permiso-texto">
          <strong>Sólo lectura:</strong> no puede crear, modificar ni borrar nada.
        </p>
        <div>
          <p className="lg-permiso-texto">Va a poder ver:</p>
          <ul className="lg-permiso-lista">
            {SE_PUEDE_VER.map((dato) => (
              <li key={dato}>{dato}</li>
            ))}
          </ul>
        </div>
      </div>

      <p className="lg-permiso-nota">
        Los datos que consulte se comparten con esa aplicación y con el proveedor de su IA. Al
        aceptar volvés a <strong><bdi>{datos.redirect_host}</bdi></strong>. El nombre lo declara
        la aplicación: aceptá sólo si la conexión la iniciaste vos.
      </p>

      <div className="lg-cuenta">
        <p>
          <span>Cuenta en uso</span>
          <b>{datos.full_name}</b>
          <span>{datos.username}</span>
        </p>
        {otraCuenta}
      </div>

      <div className="lg-acciones">
        <button
          type="button"
          className="lg-btn lg-btn-primary"
          disabled={enviando}
          onClick={() => void decidir(true)}
        >
          Permitir
        </button>
        <button
          type="button"
          className="lg-btn lg-btn-secundario"
          disabled={enviando}
          onClick={() => void decidir(false)}
        >
          Cancelar
        </button>
      </div>
      <div className="lg-status" role="status" aria-live="polite">
        {error}
      </div>
    </Marco>
  );
}
