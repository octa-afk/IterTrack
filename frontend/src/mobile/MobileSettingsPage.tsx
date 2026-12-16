import { useOutletContext } from 'react-router-dom';
import { DepotSection } from '../components/DepotSection';
import { ProfileForms } from '../components/ProfileForms';
import { SpeedLimitSection } from '../components/SpeedLimitSection';
import { TeamSection } from '../components/TeamSection';
import type { MobileOutletContext } from './context';
import { Icon } from './icons';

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
        <TeamSection cardClass="m-card" />
        <SpeedLimitSection cardClass="m-card" />
        <DepotSection cardClass="m-card" />
      </div>
    </section>
  );
}
