import { useState } from 'react';
import { Hoja } from '../components/Hoja';
import { Pildoras } from '../components/Pildoras';
import { useDashboard } from '../state/useDashboard';
import { ConnectedAppsSection } from '../components/ConnectedAppsSection';
import { DepotSection } from '../components/DepotSection';
import { GoogleSection } from '../components/GoogleSection';
import { ProfileForms } from '../components/ProfileForms';
import { SessionsSection } from '../components/SessionsSection';
import { SpeedLimitSection } from '../components/SpeedLimitSection';
import { StatusRulesSection } from '../components/StatusRulesSection';
import { TeamSection } from '../components/TeamSection';

const PESTANAS = [
  { value: 'cuenta', label: 'Cuenta' },
  { value: 'equipo', label: 'Equipo' },
  { value: 'flota', label: 'Flota' },
  { value: 'conexiones', label: 'Conexiones' },
] as const;

export default function SettingsPage() {
  const { role } = useDashboard();
  const [pestana, setPestana] = useState<(typeof PESTANAS)[number]['value']>('cuenta');
  /* Equipo y Flota son sólo del administrador. */
  const pestanas = PESTANAS.filter(
    (p) => role === 'org_admin' || (p.value !== 'equipo' && p.value !== 'flota'),
  );
  const seccion = 'hoja-sec form-card';

  /* Las pestañas ocultan sin desmontar: la vuelta de Google se procesa al montar. */
  return (
    <Hoja
      clase="ajustes-page"
      titulo="Ajustes"
      barra={<Pildoras etiqueta="Sección" opciones={pestanas} valor={pestana} onElegir={setPestana} />}
    >
      <div className="hoja-grupo" hidden={pestana !== 'cuenta'}>
        <ProfileForms cardClass={seccion} />
        <GoogleSection cardClass={seccion} />
        <SessionsSection cardClass={seccion} />
      </div>
      <div className="hoja-grupo" hidden={pestana !== 'equipo'}>
        <TeamSection cardClass={seccion} />
      </div>
      <div className="hoja-grupo" hidden={pestana !== 'flota'}>
        <SpeedLimitSection cardClass={seccion} />
        <StatusRulesSection cardClass={seccion} />
        <DepotSection cardClass={seccion} />
      </div>
      <div className="hoja-grupo" hidden={pestana !== 'conexiones'}>
        <ConnectedAppsSection cardClass={seccion} />
      </div>
    </Hoja>
  );
}
