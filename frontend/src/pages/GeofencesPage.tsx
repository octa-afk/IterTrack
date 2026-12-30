import { useState } from 'react';
import type { Geofence } from '../api/types';
import { GeofenceMap } from '../components/GeofenceMap';
import { GeofenceForm, GeofenceTabs, type Pestana } from '../components/Geofences';
import { Mark } from '../components/Mark';
import { Toast } from '../components/Toast';
import { mapaActual } from '../lib/mapHandle';
import { borradorDe, borradorNuevo, useGeofences } from '../state/useGeofences';

/* Lateral a la izquierda, panel a la derecha. */
const MARGEN = { izquierda: 280, arriba: 90, derecha: 400, abajo: 50 };

/*
 * Geocercas en escritorio: el mapa a la vista, como en el Panel, y en la columna
 * derecha las zonas, sus movimientos o el formulario de la que se edita.
 */
export default function GeofencesPage() {
  const geo = useGeofences();
  const { borrador, setBorrador, puedeEditar } = geo;
  const [pestana, setPestana] = useState<Pestana>('zonas');

  const elegir = (zona: Geofence) => {
    if (puedeEditar) {
      setBorrador(borradorDe(zona));
      return;
    }
    mapaActual()?.flyTo([zona.lat, zona.lng], 14, { duration: 0.6 });
  };

  const crear = () => {
    const centro = mapaActual()?.getCenter();
    if (centro) setBorrador(borradorNuevo(centro.lat, centro.lng));
  };

  return (
    <div className="grid">
      <GeofenceMap
        zonas={geo.zonas}
        borrador={borrador}
        onCambiar={geo.cambiar}
        onElegir={elegir}
        margen={MARGEN}
      />
      <Toast kind="error" mensaje={geo.error} onCerrar={() => geo.setError('')} />
      <Toast kind="ok" mensaje={geo.aviso} onCerrar={() => geo.setAviso('')} />
      <div className="col">
        <div className="card mapcard">
          <div className="card-h">
            <span className="map-mark">
              <Mark decorative compacto />
            </span>
            <h3>Geocercas</h3>
          </div>
        </div>
      </div>
      <div className="col">
        <div className="card geo-panel">
          <div className="geo-h">
            <h3>
              {borrador ? (borrador.id === null ? 'Nueva geocerca' : 'Editar geocerca') : 'Geocercas'}
            </h3>
            {borrador ? (
              <button type="button" aria-label="Cerrar sin guardar" onClick={() => setBorrador(null)}>
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" />
                </svg>
              </button>
            ) : (
              puedeEditar && (
                <button type="button" aria-label="Nueva geocerca" onClick={crear}>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M12 5v14M5 12h14" />
                  </svg>
                </button>
              )
            )}
          </div>
          {borrador ? (
            <GeofenceForm
              key={borrador.id ?? 'nueva'}
              geo={geo}
              borrador={borrador}
              onListo={() => setBorrador(null)}
            />
          ) : (
            <GeofenceTabs geo={geo} pestana={pestana} onPestana={setPestana} onElegir={elegir} />
          )}
        </div>
      </div>
    </div>
  );
}
