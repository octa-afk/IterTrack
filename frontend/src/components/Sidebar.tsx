import { Link, NavLink, useNavigate } from 'react-router-dom';
import { useDashboard } from '../state/useDashboard';
import { Mark } from './Mark';
import { ThemeToggle } from './ThemeToggle';

/*
 * `to` navega; sin `to` la sección todavía no existe y se muestra deshabilitada
 * (S5). Nada de páginas vacías: el usuario ve que no está, no un placeholder.
 */
const NAV_ITEMS: {
  label: string;
  to?: string;
  icon: React.ReactNode;
}[] = [
  { label: 'Panel', to: '/map', icon: <path d="M3 11l9-8 9 8v10h-6v-6H9v6H3z" /> },
  {
    label: 'Camiones',
    to: '/fleet',
    // Camión de perfil con caja, cabina y ruedas (Lucide `truck`): sin ruedas el
    // contorno se lee como una carpeta a 21 px.
    icon: (
      <>
        <path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2" />
        <path d="M15 18H9" />
        <path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.62l-3.48-4.35A1 1 0 0 0 17.52 8H14" />
        <circle cx="17" cy="18" r="2" />
        <circle cx="7" cy="18" r="2" />
      </>
    ),
  },
  {
    label: 'Rutas',
    to: '/viajes',
    icon: (
      <>
        {/* Pin de destino (Lucide `map-pin`): la curva en «S» que había acá se
            confundía con el logo, que ahora también es una «S». */}
        <path d="M12 21s-6-5.2-6-10a6 6 0 0 1 12 0c0 4.8-6 10-6 10z" />
        <circle cx="12" cy="11" r="2.2" />
      </>
    ),
  },
  {
    label: 'Geocercas',
    to: '/geocercas',
    icon: (
      <>
        <circle cx="12" cy="12" r="9" strokeDasharray="3.5 3" />
        <circle cx="12" cy="12" r="2.4" />
      </>
    ),
  },
  { label: 'Reportes', to: '/reportes', icon: <path d="M3 12h4l3-8 4 16 3-8h4" /> },
  {
    label: 'Ajustes',
    to: '/ajustes',
    // Engranaje de ocho dientes (Lucide `settings`). El path anterior tenía la
    // geometría cruzada y a 21 px se veía como un borrón.
    icon: (
      <>
        <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
        <circle cx="12" cy="12" r="3" />
      </>
    ),
  },
];

interface SidebarProps {
  navOpen: boolean;
  onToggleNav: () => void;
  onLogout: () => void;
}

/*
 * El lateral concentra ahora la identidad y los controles de la flota: la
 * búsqueda que filtra `filters.q` (mapa, lista y hoja móvil), el contador de
 * alertas y el perfil. Antes vivían en una barra superior que se comía 64 px de
 * alto de mapa; acá no ocupan superficie del mapa.
 */
export function Sidebar({ navOpen, onToggleNav, onLogout }: SidebarProps) {
  const navigate = useNavigate();
  const { trucks, setFilter, userInitials } = useDashboard();
  const alertCount = trucks.filter((t) => t.status === 'alert').length;
  const toggleLabel = navOpen ? 'Ocultar panel lateral' : 'Mostrar panel lateral';

  return (
    <aside className="side" id="sidebar">
      <div className="side-in">
        <div className="side-head">
          <button
            className="navtoggle"
            id="navToggle"
            type="button"
            aria-controls="sidebar"
            aria-expanded={navOpen}
            aria-label={toggleLabel}
            title={toggleLabel}
            onClick={onToggleNav}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <rect x="3" y="4" width="18" height="16" rx="3" />
              <path d="M9 4v16" />
            </svg>
          </button>
          <div className="logo">
            <Mark />
            IterTrack
          </div>
        </div>

        <nav aria-label="Principal">
          {NAV_ITEMS.map((item) =>
            item.to ? (
              <NavLink
                key={item.label}
                to={item.to}
                className={({ isActive }) => (isActive ? 'on' : undefined)}
              >
                <svg viewBox="0 0 24 24">{item.icon}</svg>
                {item.label}
              </NavLink>
            ) : (
              <a
                key={item.label}
                aria-disabled="true"
                title="Próximamente"
                className="soon"
              >
                <svg viewBox="0 0 24 24">{item.icon}</svg>
                {item.label}
              </a>
            ),
          )}
        </nav>

        <div className="side-foot">
          <button
            className="al"
            id="alertBtn"
            type="button"
            onClick={() => {
              setFilter({ view: 'alert' });
              navigate('/map');
            }}
            title="Ver sólo los camiones en alerta"
          >
            {alertCount} alertas
          </button>
          <ThemeToggle />
          <Link className="avatar" to="/ajustes" title="Tu perfil" aria-label="Tu perfil">
            {userInitials}
          </Link>
        </div>

        <button className="logout" id="btn-logout" type="button" onClick={onLogout}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M9 21H5V3h4M16 17l5-5-5-5M21 12H9" />
          </svg>
          Salir
        </button>
      </div>
    </aside>
  );
}
