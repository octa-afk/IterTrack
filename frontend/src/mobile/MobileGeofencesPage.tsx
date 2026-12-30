import { useEffect, useState } from 'react';
import { useNavigate, useOutletContext, useSearchParams } from 'react-router-dom';
import { GeofenceMap } from '../components/GeofenceMap';
import { GeofenceForm, GeofenceTabs, type Pestana } from '../components/Geofences';
import { Toast } from '../components/Toast';
import { mapaActual } from '../lib/mapHandle';
import { borradorDe, borradorNuevo, useGeofences } from '../state/useGeofences';
import type { MobileOutletContext } from './context';
import { Icon } from './icons';

/* Alto de la hoja de edición: el mismo 56% de `.geo-hoja`. */
const ALTO_HOJA = 0.56;

/*
 * Geocercas en móvil. La lista es una pantalla común; editar es
 * `/geocercas?zona=<id>` (o `?zona=nueva`), con el mapa arriba y el formulario en
 * una hoja, así «Atrás» vuelve a la lista. `MobileLayout` muestra el mapa sólo
 * cuando está ese parámetro.
 */
export default function MobileGeofencesPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { openDrawer } = useOutletContext<MobileOutletContext>();
  const geo = useGeofences();
  const { borrador, setBorrador, zonas, puedeEditar } = geo;
  const [pestana, setPestana] = useState<Pestana>('zonas');
  const zona = params.get('zona');

  useEffect(() => {
    if (zona === null) {
      setBorrador(null);
      return;
    }
    if (!zonas || !puedeEditar) return;
    if (zona === 'nueva') {
      const centro = mapaActual()?.getCenter();
      if (centro) setBorrador(borradorNuevo(centro.lat, centro.lng));
      return;
    }
    const elegida = zonas.find((z) => String(z.id) === zona);
    if (elegida) setBorrador(borradorDe(elegida));
    else navigate('/geocercas', { replace: true });
    // `zonas` cambia al guardar, cuando ya se está volviendo a la lista.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zona, zonas === null, puedeEditar]);

  const volver = () => navigate('/geocercas', { replace: true });

  return (
    <section className={zona === null ? 'm-screen' : 'm-screen m-screen--map'}>
      <Toast kind="error" mensaje={geo.error} onCerrar={() => geo.setError('')} />
      <Toast kind="ok" mensaje={geo.aviso} onCerrar={() => geo.setAviso('')} />
      {zona === null ? (
        <>
          <header className="m-appbar">
            <button
              className="m-btn-round"
              type="button"
              onClick={openDrawer}
              aria-label="Abrir menú"
            >
              <Icon name="menu" />
            </button>
            <h1>Geocercas</h1>
            {zonas && <span className="m-count">{zonas.length}</span>}
            {puedeEditar && (
              <button
                className="m-btn-round"
                type="button"
                onClick={() => navigate('/geocercas?zona=nueva')}
                aria-label="Nueva geocerca"
              >
                <Icon name="plus" />
              </button>
            )}
          </header>
          <GeofenceTabs
            geo={geo}
            pestana={pestana}
            onPestana={setPestana}
            onElegir={puedeEditar ? (z) => navigate(`/geocercas?zona=${z.id}`) : undefined}
          />
        </>
      ) : (
        <>
          <header className="m-appbar geo-barra">
            <button className="m-btn-round" type="button" onClick={volver} aria-label="Volver sin guardar">
              <Icon name="back" />
            </button>
            <h1>{zona === 'nueva' ? 'Nueva geocerca' : 'Editar geocerca'}</h1>
          </header>
          {borrador && (
            <>
              <GeofenceMap
                zonas={zonas}
                borrador={borrador}
                onCambiar={geo.cambiar}
                onElegir={() => {}}
                margen={{
                  izquierda: 24,
                  arriba: 100,
                  derecha: 24,
                  abajo: Math.round(window.innerHeight * ALTO_HOJA) + 16,
                }}
              />
              <div className="geo-hoja">
                <GeofenceForm key={zona} geo={geo} borrador={borrador} onListo={volver} />
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
