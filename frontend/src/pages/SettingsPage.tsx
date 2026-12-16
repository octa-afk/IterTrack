import { ProfileForms } from '../components/ProfileForms';
import { TeamSection } from '../components/TeamSection';

export default function SettingsPage() {
  return (
    <div className="section-page ajustes-page">
      <ProfileForms cardClass="card form-card" />
      <TeamSection cardClass="card form-card" />
    </div>
  );
}
