import { useEffect, useRef } from 'react';
import L from 'leaflet';
import type { Geofence } from '../api/types';
import { redondearRadio } from '../lib/geocercas';
import { mapaActual, useMapa } from '../lib/mapHandle';
import { useTema } from '../lib/tema';
import type { Borrador } from '../state/useGeofences';
import { useDashboard } from '../state/useDashboard';

interface Props {
  zonas: Geofence[] | null;
  borrador: Borrador | null;
  onCambiar: (cambios: Partial<Borrador>) => void;
  onElegir: (zona: Geofence) => void;
  /** Espacio que tapan los paneles, para encuadrar en lo que queda a la vista. */
  margen: { izquierda: number; arriba: number; derecha: number; abajo: number };
}

const M_POR_GRADO = 111_320;

/** El punto del borde que queda al este: de ahí se arrastra el radio. */
function borde(lat: number, lng: number, radio: number): L.LatLngTuple {
  return [lat, lng + radio / (M_POR_GRADO * Math.cos((lat * Math.PI) / 180))];
}

const manija = (clase: string) =>
  L.divIcon({ className: '', iconSize: [44, 44], html: `<span class="geo-manija ${clase}"></span>` });

/*
 * Dibuja las zonas sobre el mapa que ya montó el layout, y las manijas de la que
 * se está editando. No renderiza nada: todo vive en capas de Leaflet que se
 * retiran al salir de la sección.
 */
export function GeofenceMap({ zonas, borrador, onCambiar, onElegir, margen }: Props) {
  const { tema } = useTema();
  const { ready } = useDashboard();
  const mapa = useMapa();
  const color = tema === 'dark' ? '#93afff' : '#2a52c4';
  const editando = borrador !== null;
  const idEditado = borrador?.id ?? null;

  const ultimo = useRef({ borrador, onCambiar, onElegir, margen });
  useEffect(() => {
    ultimo.current = { borrador, onCambiar, onElegir, margen };
  });

  const encuadrar = (limites: L.LatLngBounds, maxZoom: number) => {
    const map = mapaActual();
    if (!map) return;
    /* En móvil el mapa puede venir de estar oculto, con tamaño cero. */
    map.invalidateSize({ animate: false });
    if (!map.getSize().x) return;
    const m = ultimo.current.margen;
    map.fitBounds(limites, {
      paddingTopLeft: [m.izquierda, m.arriba],
      paddingBottomRight: [m.derecha, m.abajo],
      maxZoom,
      animate: false,
    });
  };

  /* Las zonas guardadas. Mientras se edita una, las demás quedan de referencia. */
  useEffect(() => {
    const map = mapa;
    if (!map || !zonas) return;
    const capa = L.layerGroup().addTo(map);
    for (const zona of zonas) {
      if (zona.id === idEditado) continue;
      const circulo = L.circle([zona.lat, zona.lng], {
        radius: zona.radius_m,
        color,
        weight: 2,
        opacity: editando ? 0.45 : 0.9,
        fillOpacity: editando ? 0.04 : 0.1,
        interactive: !editando,
      }).addTo(capa);
      /* Nodo de texto y no HTML: el nombre lo escribe un usuario. Va sobre el borde
         de arriba para no tapar los camiones que están adentro. */
      const nombre = document.createElement('span');
      nombre.textContent = zona.name;
      L.tooltip({ permanent: true, direction: 'top', className: 'geo-nombre' })
        .setLatLng([zona.lat + zona.radius_m / M_POR_GRADO, zona.lng])
        .setContent(nombre)
        .addTo(capa);
      circulo.on('click', () => ultimo.current.onElegir(zona));
    }
    return () => {
      capa.remove();
    };
  }, [mapa, zonas, idEditado, editando, color]);

  /* Primer encuadre de la sección: todas las zonas. Espera a `ready` porque
     `MapView` encuadra la flota cuando llega y ganaría el último. */
  const encuadrado = useRef(false);
  useEffect(() => {
    if (!mapa || !ready || !zonas || encuadrado.current || editando) return;
    encuadrado.current = true;
    if (!zonas.length) return;
    const limites = L.latLngBounds([]);
    for (const z of zonas) limites.extend(L.latLng(z.lat, z.lng).toBounds(z.radius_m * 2));
    encuadrar(limites, 14);
  }, [mapa, ready, zonas, editando]);

  /* La zona en edición: círculo y dos manijas, centro y borde. */
  const piezas = useRef<{ circulo: L.Circle; centro: L.Marker; radio: L.Marker } | null>(null);
  const arrastrandoRadio = useRef(false);
  useEffect(() => {
    const map = mapa;
    const inicial = ultimo.current.borrador;
    if (!map || !editando || !ready || !inicial) return;
    encuadrado.current = true;

    const posicion: L.LatLngTuple = [inicial.lat, inicial.lng];
    const circulo = L.circle(posicion, {
      radius: inicial.radius_m,
      color,
      weight: 2.5,
      fillOpacity: 0.13,
      interactive: false,
    }).addTo(map);
    const centro = L.marker(posicion, {
      icon: manija('geo-manija--centro'),
      draggable: true,
      zIndexOffset: 2000,
      title: 'Arrastrar para mover la zona',
    }).addTo(map);
    const radio = L.marker(borde(inicial.lat, inicial.lng, inicial.radius_m), {
      icon: manija('geo-manija--radio'),
      draggable: true,
      zIndexOffset: 2001,
      title: 'Arrastrar para cambiar el radio',
    }).addTo(map);
    piezas.current = { circulo, centro, radio };

    const mover = ({ lat, lng }: L.LatLng) => ultimo.current.onCambiar({ lat, lng });
    centro.on('drag', () => mover(centro.getLatLng()));
    radio.on('dragstart', () => {
      arrastrandoRadio.current = true;
    });
    radio.on('drag', () =>
      ultimo.current.onCambiar({
        radius_m: redondearRadio(centro.getLatLng().distanceTo(radio.getLatLng())),
      }),
    );
    radio.on('dragend', () => {
      arrastrandoRadio.current = false;
      const b = ultimo.current.borrador;
      if (b) radio.setLatLng(borde(b.lat, b.lng, b.radius_m));
    });
    const tocar = (e: L.LeafletMouseEvent) => mover(e.latlng.wrap());
    map.on('click', tocar);

    encuadrar(L.latLng(posicion).toBounds(inicial.radius_m * 2.4), 16);

    return () => {
      map.off('click', tocar);
      circulo.remove();
      centro.remove();
      radio.remove();
      piezas.current = null;
      arrastrandoRadio.current = false;
    };
  }, [mapa, editando, idEditado, ready, color]);

  useEffect(() => {
    const p = piezas.current;
    if (!p || !borrador) return;
    p.circulo.setLatLng([borrador.lat, borrador.lng]).setRadius(borrador.radius_m);
    p.centro.setLatLng([borrador.lat, borrador.lng]);
    if (!arrastrandoRadio.current) {
      p.radio.setLatLng(borde(borrador.lat, borrador.lng, borrador.radius_m));
    }
  }, [borrador]);

  /* Se ubicó por dirección o depósito: puede haber quedado fuera de la vista. */
  const ubicaciones = borrador?.ubicaciones ?? 0;
  useEffect(() => {
    const b = ultimo.current.borrador;
    if (ubicaciones && b) encuadrar(L.latLng(b.lat, b.lng).toBounds(b.radius_m * 2.4), 16);
  }, [ubicaciones]);

  return null;
}
