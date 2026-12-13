import { FleetList } from '../components/FleetList';
import { Mark } from '../components/Mark';
import { TruckDetail } from '../components/TruckDetail';
import { useDashboard } from '../state/useDashboard';

/*
 * Panel de escritorio: la pastilla «Mapa en vivo» y el panel de flota flotando
 * sobre el mapa. El mapa y el shell (sidebar, provider) los aporta
 * `DashboardLayout`, que los mantiene montados entre secciones. En un
 * dispositivo móvil el panel lo resuelve `MobileLayout`, así que esta página
 * nunca se monta ahí.
 *
 * La pastilla lleva el logo de IterTrack sólo con el lateral plegado (lo decide
 * el CSS), para que la marca no aparezca dos veces. El detalle del camión
 * elegido es una tarjeta debajo del listado, en la misma columna: la lista se
 * achica para dejarle lugar y, sin camión elegido, la tarjeta no existe.
 */
export default function MapPage() {
  const { selectedTruck } = useDashboard();
  return (
    <div className="grid">
      <div className="col">
        <div className="card mapcard">
          <div className="card-h">
            <span className="map-mark">
              <Mark decorative compacto />
            </span>
            <h3>Mapa en vivo</h3>
          </div>
        </div>
      </div>
      <div className="col">
        <FleetList />
        {selectedTruck && <TruckDetail />}
      </div>
    </div>
  );
}
