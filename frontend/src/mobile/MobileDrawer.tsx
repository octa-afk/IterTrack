import { useEffect, useRef } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import { Mark } from '../components/Mark';
import { useDashboard } from '../state/useDashboard';
import { Icon } from './icons';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';

interface MobileDrawerProps {
  open: boolean;
  onClose: () => void;
  onLogout: () => void;
}

const NAV = [
  { to: '/map', icon: 'home', label: 'Panel' },
  { to: '/fleet', icon: 'truck', label: 'Camiones' },
  { to: '/viajes', icon: 'route', label: 'Rutas' },
  { to: '/geocercas', icon: 'geofence', label: 'Geocercas' },
  { to: '/reportes', icon: 'report', label: 'Reportes' },
  { to: '/ajustes', icon: 'settings', label: 'Ajustes' },
] as const;

/*
 * Drawer del diseño móvil: navegación principal, alertas y sesión. Reusa el
 * mismo `userInitials` del contexto que el topbar de escritorio y `setFilter`
 * para que "Alertas" abra la flota ya filtrada por estado de alerta.
 */
export function MobileDrawer({ open, onClose, onLogout }: MobileDrawerProps) {
  const { trucks, userInitials, setFilter } = useDashboard();
  const navigate = useNavigate();
  const alerts = trucks.filter((truck) => truck.status === 'alert').length;

  /* Con el menú abierto el foco pasa adentro, Esc lo cierra y al salir vuelve. */
  const cerrar = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const previo = document.activeElement as HTMLElement | null;
    cerrar.current?.focus({ preventScroll: true });
    const tecla = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      onClose();
    };
    document.addEventListener('keydown', tecla);
    return () => {
      document.removeEventListener('keydown', tecla);
      previo?.focus?.({ preventScroll: true });
    };
  }, [open, onClose]);

  useCerrarConAtras(open, onClose);

  /* Elegir la pantalla actual sólo cierra: navegar de nuevo repetiría la entrada del historial. */
  const { pathname, search } = useLocation();
  const elegir = (to: string) => (e: React.MouseEvent) => {
    if (to === pathname + search) e.preventDefault();
    onClose();
  };

  const verAlertas = () => {
    setFilter({ view: 'alert', status: 'all' });
    onClose();
    navigate('/fleet');
  };

  return (
    <>
      <div
        className={`m-scrim${open ? ' m-scrim--on' : ''}`}
        onClick={onClose}
        aria-hidden="true"
      />
      <nav
        className={`m-drawer${open ? ' m-drawer--on' : ''}`}
        aria-label="Menú principal"
        aria-hidden={!open}
        inert={!open}
      >
        <div className="m-drawer__head">
          <div className="m-brand">
            <Mark decorative />
            IterTrack
          </div>
          <button
            ref={cerrar}
            className="m-btn-ghost m-btn-ghost--fill"
            type="button"
            onClick={onClose}
            aria-label="Cerrar menú"
          >
            <Icon name="close" size={20} />
          </button>
        </div>

        <div className="m-nav">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={elegir(item.to)}
              className={({ isActive }) => (isActive ? 'm-on' : undefined)}
            >
              <Icon name={item.icon} size={22} stroke={1.8} />
              {item.label}
            </NavLink>
          ))}
        </div>

        <button className="m-nav__alerts" type="button" onClick={verAlertas}>
          <span>
            <Icon name="bell" size={22} stroke={1.8} />
            Alertas
          </span>
          <small>{alerts} {alerts === 1 ? 'alerta' : 'alertas'}</small>
        </button>

        <div className="m-drawer__user">
          <span className="m-avatar">{userInitials}</span>
          <Link className="m-drawer__cuenta" to="/ajustes" onClick={elegir('/ajustes')}>
            Mi cuenta
          </Link>
          <button className="m-logout" type="button" onClick={onLogout}>
            <Icon name="logout" size={18} />
            Salir
          </button>
        </div>
      </nav>
    </>
  );
}
