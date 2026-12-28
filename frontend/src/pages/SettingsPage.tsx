import { ConnectedAppsSection } from '../components/ConnectedAppsSection';
import { DepotSection } from '../components/DepotSection';
import { GoogleSection } from '../components/GoogleSection';
import { ProfileForms } from '../components/ProfileForms';
import { SessionsSection } from '../components/SessionsSection';
import { SpeedLimitSection } from '../components/SpeedLimitSection';
import { StatusRulesSection } from '../components/StatusRulesSection';
import { TeamSection } from '../components/TeamSection';

export default function SettingsPage() {
  return (
    <div className="section-page ajustes-page">
      <ProfileForms cardClass="card form-card" />
      <GoogleSection cardClass="card form-card" />
      <TeamSection cardClass="card form-card" />
      <SpeedLimitSection cardClass="card form-card" />
      <StatusRulesSection cardClass="card form-card" />
      <DepotSection cardClass="card form-card" />
      <SessionsSection cardClass="card form-card" />
      <ConnectedAppsSection cardClass="card form-card" />
    </div>
  );
}
