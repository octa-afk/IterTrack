import { useOutletContext } from 'react-router-dom';
import { ConnectedAppsSection } from '../components/ConnectedAppsSection';
import { DepotSection } from '../components/DepotSection';
import { GoogleSection } from '../components/GoogleSection';
import { ProfileForms } from '../components/ProfileForms';
import { SessionsSection } from '../components/SessionsSection';
import { SpeedLimitSection } from '../components/SpeedLimitSection';
import { StatusRulesSection } from '../components/StatusRulesSection';
import { TeamSection } from '../components/TeamSection';
import { useTema } from '../lib/tema';
import type { MobileOutletContext } from './context';
import { Icon } from './icons';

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

export default function MobileSettingsPage() {
  const { openDrawer } = useOutletContext<MobileOutletContext>();

  return (
    <section className="m-screen">
      <header className="m-appbar">
        <button className="m-btn-round" type="button" onClick={openDrawer} aria-label="Abrir menú">
          <Icon name="menu" />
        </button>
        <h1>Ajustes</h1>
      </header>

      <div className="m-list m-ajustes">
        <ProfileForms cardClass="m-card" />
        <GoogleSection cardClass="m-card" />
        <Apariencia />
        <TeamSection cardClass="m-card" />
        <SpeedLimitSection cardClass="m-card" />
      <StatusRulesSection cardClass="m-card" />
        <DepotSection cardClass="m-card" />
      <SessionsSection cardClass="m-card" />
        <ConnectedAppsSection cardClass="m-card" />
      </div>
    </section>
  );
}
