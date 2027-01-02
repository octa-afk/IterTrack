import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { me } from '../api/auth';
import type { UserResponse } from '../api/types';
import { ConnectedAppsSection } from '../components/ConnectedAppsSection';
import { DepotSection } from '../components/DepotSection';
import { GoogleSection } from '../components/GoogleSection';
import { ProfileForms } from '../components/ProfileForms';
import { SessionsSection } from '../components/SessionsSection';
import { SpeedLimitSection } from '../components/SpeedLimitSection';
import { StatusRulesSection } from '../components/StatusRulesSection';
import { TeamSection } from '../components/TeamSection';
import { useTema } from '../lib/tema';
import { useDashboard } from '../state/useDashboard';
import { Icon } from './icons';
import { Cabecera, CabeceraDetalle, Fila, Grupo } from './Piezas';

const TEMAS = [
  { valor: 'light', texto: 'Claro', icono: 'sun' },
  { valor: 'dark', texto: 'Oscuro', icono: 'moon' },
] as const;

/* En escritorio el botón de tema vive en el lateral; en móvil, acá. */
function Apariencia() {
  const { tema, alternar } = useTema();
  return (
    <div className="m-card m-apariencia">
      <div className="card-h">
        <h3 id="m-apariencia">Apariencia</h3>
      </div>
      <fieldset aria-labelledby="m-apariencia">
        {TEMAS.map((t) => (
          <label key={t.valor}>
            <input
              type="radio"
              name="tema"
              checked={tema === t.valor}
              onChange={alternar}
            />
            <Icon name={t.icono} size={20} />
            {t.texto}
          </label>
        ))}
      </fieldset>
    </div>
  );
}

const SECCIONES = {
  cuenta: 'Cuenta',
  equipo: 'Equipo',
  flota: 'Flota',
  conexiones: 'Conexiones',
} as const;

const ROLES: Record<string, string> = {
  org_admin: 'Administrador',
  platform_admin: 'Administrador de la plataforma',
  member: 'Solo lectura',
};

/*
 * Ajustes en móvil: un índice corto y cada tema en su pantalla
 * (`/ajustes?seccion=<tema>`), así «Atrás» vuelve al índice.
 */
export default function MobileSettingsPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { role, userInitials } = useDashboard();
  const [usuario, setUsuario] = useState<UserResponse | null>(null);
  const pedida = params.get('seccion');
  /* Google vuelve a `/ajustes?google=…`: lo atiende la sección Cuenta al montarse. */
  const [vuelveDeGoogle, setVuelveDeGoogle] = useState(() => params.has('google'));
  const seccion = (
    pedida && pedida in SECCIONES ? pedida : vuelveDeGoogle ? 'cuenta' : null
  ) as keyof typeof SECCIONES | null;

  useEffect(() => {
    let vigente = true;
    me()
      .then((u) => vigente && setUsuario(u))
      .catch(() => {
        /* Sin estos datos el índice sirve igual. */
      });
    return () => {
      vigente = false;
    };
  }, [seccion]);

  if (seccion) {
    return (
      <section className="m-screen">
        <CabeceraDetalle
          titulo={SECCIONES[seccion]}
          volver={() => {
            setVuelveDeGoogle(false);
            navigate('/ajustes');
          }}
          etiquetaVolver="Volver a ajustes"
        />
        <div className="m-list m-ajustes">
          {seccion === 'cuenta' && (
            <>
              <ProfileForms cardClass="m-card" />
              <GoogleSection cardClass="m-card" />
              <SessionsSection cardClass="m-card" />
            </>
          )}
          {seccion === 'equipo' && <TeamSection cardClass="m-card" />}
          {seccion === 'flota' && (
            <>
              <SpeedLimitSection cardClass="m-card" />
              <StatusRulesSection cardClass="m-card" />
              <DepotSection cardClass="m-card" />
            </>
          )}
          {seccion === 'conexiones' && <ConnectedAppsSection cardClass="m-card" />}
        </div>
      </section>
    );
  }

  const ir = (s: keyof typeof SECCIONES) => () => navigate(`/ajustes?seccion=${s}`);

  return (
    <section className="m-screen">
      <Cabecera titulo="Ajustes" />
      <div className="m-grupo">
        <div className="m-grupo__caja m-persona">
          <span className="m-avatar">{userInitials}</span>
          <div>
            <b>{usuario?.full_name || usuario?.username || 'Tu cuenta'}</b>
            <span>{ROLES[role] ?? role}</span>
          </div>
        </div>
      </div>
      <Grupo>
        <Fila
          icono={<Icon name="user" size={20} />}
          titulo="Cuenta"
          sub="Perfil, contraseña y sesiones"
          onClick={ir('cuenta')}
        />
        <Fila
          icono={<Icon name="link" size={20} />}
          titulo="Conexiones"
          sub="Aplicaciones conectadas"
          onClick={ir('conexiones')}
        />
      </Grupo>
      {role === 'org_admin' && (
        <Grupo titulo="Organización">
          <Fila
            icono={<Icon name="team" size={20} />}
            titulo="Equipo"
            sub="Invitación e integrantes"
            onClick={ir('equipo')}
          />
          <Fila
            icono={<Icon name="truck" size={20} />}
            titulo="Flota"
            sub="Velocidad máxima, estados y depósito"
            onClick={ir('flota')}
          />
        </Grupo>
      )}
      <div className="m-ajustes">
        <Apariencia />
      </div>
    </section>
  );
}
