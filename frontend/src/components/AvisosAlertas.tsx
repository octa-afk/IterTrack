import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { listGeofenceEvents } from '../api/geofences';
import { iniciarPolling } from '../state/polling';
import { useDashboard } from '../state/useDashboard';
import { Toast } from './Toast';

const REFRESCO_MS = 10_000;
/* Una salida sin señal llega tarde: se mira un rato hacia atrás y se compara por id. */
const VENTANA_MS = 3_600_000;
/* Un camión que oscila en el límite no avisa en cada lectura. */
const PAUSA_MS = 30_000;
const DURACION_MS = 5000;
/* Con más avisos en espera se muestra uno solo que los resume. */
const MAX_COLA = 3;

interface Aviso {
  clave: string;
  mensaje: string;
  truckId: number;
}

/*
 * Avisos de alertas en vivo, en cualquier sección: excesos de velocidad y
 * entradas o salidas de geocerca marcadas como alerta. Lo que ya estaba en
 * alerta al abrir la app no avisa: está en el contador.
 */
export function AvisosAlertas() {
  const { trucks, ready, select, setFilter } = useDashboard();
  const navigate = useNavigate();
  const [cola, setCola] = useState<Aviso[]>([]);

  const previos = useRef<Map<number, string> | null>(null);
  const avisados = useRef(new Map<number, number>());
  useEffect(() => {
    if (!ready) return;
    const antes = previos.current;
    previos.current = new Map(trucks.map((t) => [t.id, t.status]));
    if (!antes) return;
    const ahora = Date.now();
    const nuevos = trucks.filter(
      (t) =>
        t.status === 'alert' &&
        antes.has(t.id) &&
        antes.get(t.id) !== 'alert' &&
        ahora - (avisados.current.get(t.id) ?? 0) >= PAUSA_MS,
    );
    if (!nuevos.length) return;
    for (const t of nuevos) avisados.current.set(t.id, ahora);
    setCola((c) => [
      ...c,
      ...nuevos.map((t) => ({
        clave: `v${t.id}-${ahora}`,
        mensaje: `${t.plate} superó la velocidad máxima: ${t.speed} km/h`,
        truckId: t.id,
      })),
    ]);
  }, [trucks, ready]);

  useEffect(() => {
    let vigente = true;
    let ultimo: number | null = null;
    const polling = iniciarPolling(async () => {
      const { items } = await listGeofenceEvents(new Date(Date.now() - VENTANA_MS), true, 50);
      if (!vigente) return;
      const desde = ultimo;
      ultimo = Math.max(desde ?? 0, ...items.map((e) => e.id));
      if (desde === null) return;
      const nuevos = items.filter((e) => e.id > desde).reverse();
      if (!nuevos.length) return;
      setCola((c) => [
        ...c,
        ...nuevos.map((e) => ({
          clave: `g${e.id}`,
          mensaje: `${e.plate} ${e.kind === 'exit' ? 'salió de' : 'entró a'} ${e.geofence_name}`,
          truckId: e.truck_id,
        })),
      ]);
    }, REFRESCO_MS);
    return () => {
      vigente = false;
      polling.detener();
    };
  }, []);

  const aviso = cola[0];
  if (!aviso) return null;
  const resumen = cola.length > MAX_COLA;
  const cerrar = () => setCola((c) => (resumen ? [] : c.slice(1)));

  const ver = () => {
    /* Sin filtros: si no, el camión del aviso podría estar escondido. */
    setFilter({ q: '', status: 'all', view: 'all' });
    if (!resumen) select(aviso.truckId);
    navigate('/map');
    cerrar();
  };

  return (
    <Toast
      key={resumen ? 'resumen' : aviso.clave}
      kind="error"
      mensaje={resumen ? `${cola.length} alertas nuevas` : aviso.mensaje}
      duracion={DURACION_MS}
      accion={{ etiqueta: 'Ver en mapa', onElegir: ver }}
      onCerrar={cerrar}
    />
  );
}
