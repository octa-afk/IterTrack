import { Suspense, useEffect } from 'react';
import { Route, Routes } from 'react-router-dom';
import { useBarraSistema } from './mobile/useBarraSistema';
import { useMediaQuery } from './mobile/useMediaQuery';
import { useAtajoLogo } from './lib/logoVariante';
import { adelantar, diferida } from './lib/diferida';
import LoginPage from './pages/LoginPage';

/*
 * Cada pantalla es un archivo aparte: el ingreso no espera al mapa ni a los
 * reportes. Las de este dispositivo se adelantan cuando el navegador queda libre.
 */
const RegisterPage = diferida(() => import('./pages/RegisterPage'));
const AutorizarPage = diferida(() => import('./pages/AutorizarPage'));

const escritorio = {
  Layout: diferida(() =>
    import('./components/DashboardLayout').then((m) => ({ default: m.DashboardLayout })),
  ),
  Mapa: diferida(() => import('./pages/MapPage')),
  Camiones: diferida(() => import('./pages/FleetPage')),
  Rutas: diferida(() => import('./pages/TripsPage')),
  Geocercas: diferida(() => import('./pages/GeofencesPage')),
  Reportes: diferida(() => import('./pages/ReportsPage')),
  Ajustes: diferida(() => import('./pages/SettingsPage')),
};

const movil = {
  Layout: diferida(() =>
    import('./mobile/MobileLayout').then((m) => ({ default: m.MobileLayout })),
  ),
  Mapa: diferida(() => import('./mobile/MobileMapPage')),
  Camiones: diferida(() => import('./mobile/MobileFleetPage')),
  Rutas: diferida(() => import('./mobile/MobileTripsPage')),
  Geocercas: diferida(() => import('./mobile/MobileGeofencesPage')),
  Reportes: diferida(() => import('./mobile/MobileReportsPage')),
  Ajustes: diferida(() => import('./mobile/MobileSettingsPage')),
};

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
  useEffect(() => adelantar(Object.values(mobile ? movil : escritorio)), [mobile]);

  return (
    <Suspense fallback={null}>
    <Routes>
      <Route path="/" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      {/* Permiso para una aplicación MCP: sin shell, igual en los dos diseños. */}
      <Route path="/autorizar" element={<AutorizarPage />} />
      {mobile ? (
        <Route element={<movil.Layout />}>
          <Route path="/map" element={<movil.Mapa />} />
          <Route path="/fleet" element={<movil.Camiones />} />
          <Route path="/viajes" element={<movil.Rutas />} />
          <Route path="/geocercas" element={<movil.Geocercas />} />
          <Route path="/reportes" element={<movil.Reportes />} />
          <Route path="/ajustes" element={<movil.Ajustes />} />
        </Route>
      ) : (
        <Route element={<escritorio.Layout />}>
          <Route path="/map" element={<escritorio.Mapa />} />
          <Route path="/fleet" element={<escritorio.Camiones />} />
          <Route path="/viajes" element={<escritorio.Rutas />} />
          <Route path="/geocercas" element={<escritorio.Geocercas />} />
          <Route path="/reportes" element={<escritorio.Reportes />} />
          <Route path="/ajustes" element={<escritorio.Ajustes />} />
        </Route>
      )}
    </Routes>
    </Suspense>
  );
}
