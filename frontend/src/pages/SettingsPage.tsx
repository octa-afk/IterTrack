import { DepotSection } from '../components/DepotSection';
import { ProfileForms } from '../components/ProfileForms';
import { SpeedLimitSection } from '../components/SpeedLimitSection';
import { TeamSection } from '../components/TeamSection';

export default function SettingsPage() {
  return (
    <div className="section-page ajustes-page">
      <ProfileForms cardClass="card form-card" />
      <TeamSection cardClass="card form-card" />
      <SpeedLimitSection cardClass="card form-card" />
      <DepotSection cardClass="card form-card" />
    </div>
  );
}
