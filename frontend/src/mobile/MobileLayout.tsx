import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import type { Map as LeafletMap } from 'leaflet';
import { clearToken } from '../api/client';
import { AvisosAlertas } from '../components/AvisosAlertas';
import { DashboardProvider } from '../state/DashboardProvider';
import { MobileDrawer } from './MobileDrawer';
import type { MobileOutletContext } from './context';

const MapView = lazy(() => import('../components/MapView'));

const TITULOS: Record<string, string> = {
  '/map': 'Panel',
  '/fleet': 'Camiones',
  '/viajes': 'Rutas',
  '/geocercas': 'Geocercas',
  '/reportes': 'Reportes',
  '/ajustes': 'Ajustes',
};

/*
 * Shell de la SPA por debajo del ancho de teléfono.
 *
 * Igual que el layout de escritorio, el provider de la flota vive acá y no en
 * cada pantalla: cambiar de sección no reinicia el polling. El mapa también se
 * monta una sola vez y al salir del panel se oculta con `mapbox-off` —que a
 * este ancho es `display:none`— en lugar de desmontarse, así no se recrean
 * Leaflet + MapLibre ni se vuelve a pedir el estilo de OpenFreeMap.
 */
export function MobileLayout() {
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const mapRef = useRef<LeafletMap | null>(null);
  /* Al editar una geocerca (`?zona=`) también se ve el mapa. */
  const conMapa =
    pathname === '/map' || (pathname === '/geocercas' && new URLSearchParams(search).has('zona'));

  /* Cada pantalla se anuncia con su nombre (lector de pantalla e historial). */
  useEffect(() => {
    const previo = document.title;
    document.title = `${TITULOS[pathname] ?? 'IterTrack'} · IterTrack`;
    return () => {
      document.title = previo;
    };
  }, [pathname]);

  const handleReady = useCallback((map: LeafletMap) => {
    mapRef.current = map;
  }, []);

  const openDrawer = useCallback(() => setDrawerOpen(true), []);
  const closeDrawer = useCallback(() => setDrawerOpen(false), []);

  const handleLogout = () => {
    clearToken();
    navigate('/');
  };

  const outletContext: MobileOutletContext = { map: mapRef, openDrawer };

  return (
    <DashboardProvider>
      <AvisosAlertas />
      <div className="m-app">
        <div className={conMapa ? 'mapbox' : 'mapbox mapbox-off'} aria-hidden={!conMapa} inert={drawerOpen}>
          <Suspense fallback={null}>
            <MapView onReady={handleReady} showZoomControl={false} fitSelection />
          </Suspense>
        </div>

        <div className="m-content" inert={drawerOpen}>
          <Outlet context={outletContext} />
        </div>

        <MobileDrawer open={drawerOpen} onClose={closeDrawer} onLogout={handleLogout} />
      </div>
    </DashboardProvider>
  );
}
