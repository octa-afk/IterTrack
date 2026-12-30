import { Route, Routes } from 'react-router-dom';
import { DashboardLayout } from './components/DashboardLayout';
import { MobileLayout } from './mobile/MobileLayout';
import { useBarraSistema } from './mobile/useBarraSistema';
import { useMediaQuery } from './mobile/useMediaQuery';
import LoginPage from './pages/LoginPage';
import AutorizarPage from './pages/AutorizarPage';
import RegisterPage from './pages/RegisterPage';
import MapPage from './pages/MapPage';
import FleetPage from './pages/FleetPage';
import TripsPage from './pages/TripsPage';
import GeofencesPage from './pages/GeofencesPage';
import ReportsPage from './pages/ReportsPage';
import SettingsPage from './pages/SettingsPage';
import MobileMapPage from './mobile/MobileMapPage';
import MobileFleetPage from './mobile/MobileFleetPage';
import MobileTripsPage from './mobile/MobileTripsPage';
import MobileGeofencesPage from './mobile/MobileGeofencesPage';
import MobileReportsPage from './mobile/MobileReportsPage';
import MobileSettingsPage from './mobile/MobileSettingsPage';
import { useAtajoLogo } from './lib/logoVariante';

/*
 * Rutas espejo de los handlers de FastAPI (`source/main.py`): cada una
 * devuelve `index.html` y React Router resuelve el resto. Camiones vive en
 * `/fleet` porque `GET /trucks` ya es el endpoint JSON, Rutas en `/viajes`
 * porque `GET /trips` es la API de viajes, y Reportes en `/reportes` porque
 * `GET /reports` es la API de reportes.
 *
 * El shell móvil (pantallas del diseño de `extras/mobile/itertrack`) se monta
 * sólo en un dispositivo móvil: puntero táctil y sin hover. El ancho no cuenta,
 * así que achicar la ventana de una PC deja el dashboard de escritorio con sus
 * paneles flotantes. `tests/test_static_css.py` verifica que no vuelva un
 * corte por ancho.
 */
const MOBILE_DEVICE = '(hover: none) and (pointer: coarse)';

export default function App() {
  const mobile = useMediaQuery(MOBILE_DEVICE);
  useAtajoLogo();
  useBarraSistema(mobile);

  return (
    <Routes>
      <Route path="/" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      {/* Permiso para una aplicación MCP: sin shell, igual en los dos diseños. */}
      <Route path="/autorizar" element={<AutorizarPage />} />
      {mobile ? (
        <Route element={<MobileLayout />}>
          <Route path="/map" element={<MobileMapPage />} />
          <Route path="/fleet" element={<MobileFleetPage />} />
          <Route path="/viajes" element={<MobileTripsPage />} />
          <Route path="/geocercas" element={<MobileGeofencesPage />} />
          <Route path="/reportes" element={<MobileReportsPage />} />
          <Route path="/ajustes" element={<MobileSettingsPage />} />
        </Route>
      ) : (
        <Route element={<DashboardLayout />}>
          <Route path="/map" element={<MapPage />} />
          <Route path="/fleet" element={<FleetPage />} />
          <Route path="/viajes" element={<TripsPage />} />
          <Route path="/geocercas" element={<GeofencesPage />} />
          <Route path="/reportes" element={<ReportsPage />} />
          <Route path="/ajustes" element={<SettingsPage />} />
        </Route>
      )}
    </Routes>
  );
}
