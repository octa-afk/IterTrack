import { createContext } from 'react';
import type { Filters, TruckState } from '../lib/trucks';

export interface StatusRules {
  staleAfterMin: number;
  idleBelowKmh: number;
}

export interface DashboardState {
  trucks: TruckState[];
  selectedId: number | null;
  filters: Filters;
  userInitials: string;
  /** Rol del usuario autenticado; `member` es de sólo lectura. */
  role: string;
  /** Velocidad máxima de la organización, en km/h. */
  speedLimit: number;
  /** Guarda la velocidad máxima y la aplica sin recargar. */
  saveSpeedLimit: (kmh: number) => Promise<void>;
  /** Umbrales de estado de la organización. */
  statusRules: StatusRules;
  /** Guarda los umbrales y refresca la flota en vivo sin recargar. */
  saveStatusRules: (rules: StatusRules) => Promise<void>;
  ready: boolean;
  /** La última lectura de la flota falló; el poller sigue reintentando. */
  fleetError: boolean;
  visibleTrucks: TruckState[];
  /** Camión seleccionado; `null` = ninguno y el mapa no dibuja traza. */
  selectedTruck: TruckState | null;
  select: (id: number) => void;
  /** Selecciona el camión y habilita el trazo de su recorrido hecho en el mapa. */
  verRecorrido: (id: number) => void;
  setFilter: (patch: Partial<Filters>) => void;
}

export const DashboardContext = createContext<DashboardState | null>(null);
