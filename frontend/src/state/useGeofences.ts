import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, clearToken } from '../api/client';
import {
  createGeofence,
  deleteGeofence,
  listGeofenceEvents,
  listGeofences,
  updateGeofence,
} from '../api/geofences';
import type { Geofence, GeofenceEvent, GeofencePayload } from '../api/types';
import { horaCorta } from '../lib/geocercas';
import { useDashboard } from './useDashboard';

const DIAS = 7;
const REFRESCO_MS = 30_000;
const PAGINA = 50;
const LIMITE_MAX = 200;

/** Zona en edición. `id` en null = todavía no existe. */
export interface Borrador {
  id: number | null;
  name: string;
  lat: number;
  lng: number;
  radius_m: number;
  alert_on_exit: boolean;
  alert_on_enter: boolean;
  conHorario: boolean;
  desde: string;
  hasta: string;
  todaLaFlota: boolean;
  truck_ids: number[];
  /** Veces que se la ubicó sin usar el mapa: cada una lo vuelve a encuadrar. */
  ubicaciones: number;
}

export function borradorNuevo(lat: number, lng: number): Borrador {
  return {
    id: null,
    name: '',
    lat,
    lng,
    radius_m: 300,
    alert_on_exit: true,
    alert_on_enter: false,
    conHorario: true,
    desde: '22:00',
    hasta: '06:00',
    todaLaFlota: true,
    truck_ids: [],
    ubicaciones: 0,
  };
}

export function borradorDe(zona: Geofence): Borrador {
  return {
    id: zona.id,
    name: zona.name,
    lat: zona.lat,
    lng: zona.lng,
    radius_m: zona.radius_m,
    alert_on_exit: zona.alert_on_exit,
    alert_on_enter: zona.alert_on_enter,
    conHorario: zona.alert_from !== null,
    desde: zona.alert_from ? horaCorta(zona.alert_from) : '22:00',
    hasta: zona.alert_to ? horaCorta(zona.alert_to) : '06:00',
    todaLaFlota: zona.truck_ids === null,
    truck_ids: zona.truck_ids ?? [],
    ubicaciones: 0,
  };
}

function aPayload(b: Borrador): GeofencePayload {
  return {
    name: b.name.trim(),
    lat: b.lat,
    lng: b.lng,
    radius_m: b.radius_m,
    alert_on_exit: b.alert_on_exit,
    alert_on_enter: b.alert_on_enter,
    alert_from: b.conHorario ? b.desde : null,
    alert_to: b.conHorario ? b.hasta : null,
    truck_ids: b.todaLaFlota ? null : b.truck_ids,
  };
}

/** Lo que falta para poder guardar, o `''`. */
export function faltaEn(b: Borrador): string {
  if (b.name.trim().length < 2) return 'Poné un nombre de al menos 2 letras.';
  if (b.conHorario && (!b.desde || !b.hasta)) return 'Completá las dos horas.';
  if (b.conHorario && b.desde === b.hasta) return 'Las dos horas no pueden ser iguales.';
  if (!b.todaLaFlota && !b.truck_ids.length) return 'Elegí al menos un camión.';
  return '';
}

/** Zonas, movimientos y la zona en edición. Lo comparten escritorio y móvil. */
export function useGeofences() {
  const navigate = useNavigate();
  const { role } = useDashboard();
  const [zonas, setZonas] = useState<Geofence[] | null>(null);
  const [eventos, setEventos] = useState<GeofenceEvent[] | null>(null);
  const [total, setTotal] = useState(0);
  const [soloAlertas, setSoloAlertas] = useState(false);
  const [limite, setLimite] = useState(PAGINA);
  const [borrador, setBorrador] = useState<Borrador | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');

  const fallar = useCallback(
    (fallo: unknown, porDefecto: string) => {
      if (fallo instanceof ApiError && fallo.status === 401) {
        clearToken();
        navigate('/');
        return;
      }
      setError(fallo instanceof ApiError && fallo.status < 500 ? fallo.message : porDefecto);
    },
    [navigate],
  );

  useEffect(() => {
    let vigente = true;
    listGeofences()
      .then((lista) => vigente && setZonas(lista))
      .catch((fallo: unknown) => {
        if (!vigente) return;
        setZonas([]);
        fallar(fallo, 'No se pudieron cargar las geocercas');
      });
    return () => {
      vigente = false;
    };
  }, [fallar]);

  /* Los movimientos se releen solos: una alerta tiene que aparecer sin recargar. */
  const primeraLectura = useRef(true);
  useEffect(() => {
    let vigente = true;
    const leer = () => {
      const desde = new Date(Date.now() - DIAS * 86_400_000);
      listGeofenceEvents(desde, soloAlertas, limite)
        .then((pagina) => {
          if (!vigente) return;
          primeraLectura.current = false;
          setEventos(pagina.items);
          setTotal(pagina.total);
        })
        .catch((fallo: unknown) => {
          if (!vigente) return;
          // Un refresco fallido no molesta: queda lo último leído y se reintenta.
          const sinSesion = fallo instanceof ApiError && fallo.status === 401;
          if (primeraLectura.current || sinSesion) {
            primeraLectura.current = false;
            setEventos((previos) => previos ?? []);
            fallar(fallo, 'No se pudieron cargar los movimientos');
          }
        });
    };
    leer();
    const reloj = window.setInterval(() => {
      if (!document.hidden) leer();
    }, REFRESCO_MS);
    return () => {
      vigente = false;
      window.clearInterval(reloj);
    };
  }, [soloAlertas, limite, fallar]);

  const cambiar = useCallback((cambios: Partial<Borrador>) => {
    setBorrador((actual) => (actual ? { ...actual, ...cambios } : actual));
  }, []);

  /** Devuelve si se guardó, para que la pantalla cierre la edición. */
  const guardar = async (): Promise<boolean> => {
    if (!borrador) return false;
    const falta = faltaEn(borrador);
    if (falta) {
      setError(falta);
      return false;
    }
    setOcupado(true);
    setError('');
    try {
      const payload = aPayload(borrador);
      const guardada =
        borrador.id === null
          ? await createGeofence(payload)
          : await updateGeofence(borrador.id, payload);
      setZonas((lista) =>
        [...(lista ?? []).filter((z) => z.id !== guardada.id), guardada].sort((a, b) =>
          a.name.localeCompare(b.name, 'es'),
        ),
      );
      setAviso(borrador.id === null ? 'Geocerca creada.' : 'Geocerca guardada.');
      return true;
    } catch (fallo) {
      fallar(fallo, 'No se pudo guardar la geocerca');
      return false;
    } finally {
      setOcupado(false);
    }
  };

  const borrar = async (): Promise<boolean> => {
    if (borrador?.id == null) return false;
    const { id } = borrador;
    setOcupado(true);
    try {
      await deleteGeofence(id);
      setZonas((lista) => (lista ?? []).filter((z) => z.id !== id));
      setAviso('Geocerca borrada.');
      return true;
    } catch (fallo) {
      fallar(fallo, 'No se pudo borrar la geocerca');
      return false;
    } finally {
      setOcupado(false);
    }
  };

  return {
    puedeEditar: role === 'org_admin',
    zonas,
    eventos,
    soloAlertas,
    setSoloAlertas,
    hayMas: eventos !== null && eventos.length < total && limite < LIMITE_MAX,
    verMas: () => setLimite((n) => Math.min(LIMITE_MAX, n + PAGINA)),
    borrador,
    setBorrador,
    cambiar,
    guardar,
    borrar,
    ocupado,
    error,
    setError,
    aviso,
    setAviso,
  };
}

export type GeofencesState = ReturnType<typeof useGeofences>;
