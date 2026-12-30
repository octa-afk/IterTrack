import { useEffect, useId, useState, type ReactNode } from 'react';
import { listDepots } from '../api/destinations';
import type { Depot, Geofence, GeofenceEvent } from '../api/types';
import {
  PASOS,
  RADIO_MAX,
  RADIO_MIN,
  acotarRadio,
  diaDe,
  horaDe,
  llegoTarde,
  motivoAlerta,
  pasoDeRadio,
  radioDePaso,
  resumenAlertas,
  textoRadio,
} from '../lib/geocercas';
import type { Borrador, GeofencesState } from '../state/useGeofences';
import { useDashboard } from '../state/useDashboard';
import { ConfirmDialog } from './ConfirmDialog';
import { DestinationInput } from './DestinationInput';
import { GeofenceIcon } from './GeofenceIcon';

/* Piezas de la sección Geocercas que comparten escritorio y móvil. */

export type Pestana = 'zonas' | 'movimientos';

function Opciones<T extends string>({
  etiqueta,
  opciones,
  valor,
  onElegir,
}: {
  etiqueta: string;
  opciones: [T, string][];
  valor: T;
  onElegir: (valor: T) => void;
}) {
  return (
    <div className="geo-seg" role="group" aria-label={etiqueta}>
      {opciones.map(([clave, texto]) => (
        <button
          key={clave}
          type="button"
          aria-pressed={valor === clave}
          onClick={() => onElegir(clave)}
        >
          {texto}
        </button>
      ))}
    </div>
  );
}

export function GeofenceTabs({
  geo,
  pestana,
  onPestana,
  onElegir,
}: {
  geo: GeofencesState;
  pestana: Pestana;
  onPestana: (pestana: Pestana) => void;
  /** Sin esto las zonas se muestran pero no se pueden tocar. */
  onElegir?: (zona: Geofence) => void;
}) {
  return (
    <>
      <Opciones
        etiqueta="Ver"
        opciones={[
          ['zonas', 'Zonas'],
          ['movimientos', 'Movimientos'],
        ]}
        valor={pestana}
        onElegir={onPestana}
      />
      {pestana === 'zonas' ? (
        <Zonas zonas={geo.zonas} puedeEditar={geo.puedeEditar} onElegir={onElegir} />
      ) : (
        <Movimientos geo={geo} />
      )}
    </>
  );
}

function Zonas({
  zonas,
  puedeEditar,
  onElegir,
}: {
  zonas: Geofence[] | null;
  puedeEditar: boolean;
  onElegir?: (zona: Geofence) => void;
}) {
  if (!zonas) return <Vacio>Cargando geocercas…</Vacio>;
  if (!zonas.length) {
    return (
      <Vacio>
        Todavía no hay geocercas.
        {puedeEditar && ' Creá la primera con el botón +.'}
      </Vacio>
    );
  }
  return (
    <div className="geo-lista">
      {zonas.map((zona) => {
        const contenido = (
          <>
            <GeofenceIcon name="zona" />
            <b>{zona.name}</b>
            <span className="geo-dato">{textoRadio(zona.radius_m)}</span>
            <small>
              {resumenAlertas(zona)}
              <br />
              {alcance(zona.truck_ids)}
              {!zona.enabled && ' · Desactivada'}
            </small>
          </>
        );
        return onElegir ? (
          <button key={zona.id} type="button" className="geo-item" onClick={() => onElegir(zona)}>
            {contenido}
          </button>
        ) : (
          <div key={zona.id} className="geo-item">
            {contenido}
          </div>
        );
      })}
    </div>
  );
}

function alcance(camiones: number[] | null): string {
  if (camiones === null) return 'Toda la flota';
  return camiones.length === 1 ? '1 camión' : `${camiones.length} camiones`;
}

function Movimientos({ geo }: { geo: GeofencesState }) {
  const { eventos, soloAlertas, setSoloAlertas, hayMas, verMas } = geo;
  const dias: [string, GeofenceEvent[]][] = [];
  for (const evento of eventos ?? []) {
    const dia = diaDe(evento.occurred_at);
    const grupo = dias[dias.length - 1];
    if (grupo?.[0] === dia) grupo[1].push(evento);
    else dias.push([dia, [evento]]);
  }

  return (
    <div className="geo-lista">
      <label className="geo-filtro">
        <input
          type="checkbox"
          checked={soloAlertas}
          onChange={(e) => setSoloAlertas(e.target.checked)}
        />
        Sólo alertas
      </label>
      {!eventos && <Vacio>Cargando movimientos…</Vacio>}
      {eventos && !eventos.length && (
        <Vacio>
          {soloAlertas
            ? 'No hubo alertas en los últimos 7 días.'
            : 'Ningún camión entró ni salió de una zona en los últimos 7 días.'}
        </Vacio>
      )}
      {dias.map(([dia, lista]) => (
        <section key={dia} className="geo-dia">
          <h4>{dia}</h4>
          {lista.map((evento) => (
            <Movimiento key={evento.id} evento={evento} />
          ))}
        </section>
      ))}
      {hayMas && (
        <button type="button" className="geo-mas" onClick={verMas}>
          Ver más
        </button>
      )}
    </div>
  );
}

function Movimiento({ evento }: { evento: GeofenceEvent }) {
  const salida = evento.kind === 'exit';
  return (
    <article className="geo-item">
      <GeofenceIcon name={evento.is_alert ? 'alerta' : salida ? 'salida' : 'entrada'} />
      <b>
        {evento.plate} {salida ? 'salió' : 'entró'}
      </b>
      <time dateTime={evento.occurred_at} className="geo-dato geo-hora">
        {horaDe(evento.occurred_at)}
      </time>
      <small>
        {evento.geofence_name}
        {evento.is_alert && (
          <>
            <br />
            <strong>Alerta:</strong> {motivoAlerta(evento)}
          </>
        )}
        {llegoTarde(evento) && (
          <>
            <br />
            Se informó tarde: {diaDe(evento.detected_at).toLowerCase()} a las{' '}
            {horaDe(evento.detected_at)}
          </>
        )}
      </small>
    </article>
  );
}

function Vacio({ children }: { children: ReactNode }) {
  return (
    <p className="geo-vacio" role="status">
      {children}
    </p>
  );
}

function Interruptor({
  activo,
  onCambiar,
  children,
}: {
  activo: boolean;
  onCambiar: (activo: boolean) => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={activo}
      className="geo-switch"
      onClick={() => onCambiar(!activo)}
    >
      {children}
      <span aria-hidden="true" />
    </button>
  );
}

function Radio({ metros, onCambiar }: { metros: number; onCambiar: (metros: number) => void }) {
  const id = useId();
  /* Lo que se está escribiendo; null = se muestra el radio de la zona. */
  const [texto, setTexto] = useState<string | null>(null);
  const confirmar = () => {
    if (texto?.trim()) onCambiar(acotarRadio(Number(texto)));
    setTexto(null);
  };
  return (
    <div className="field">
      <label htmlFor={id}>Radio en metros</label>
      <div className="geo-radio">
        <input
          type="range"
          min={0}
          max={PASOS}
          step={10}
          value={pasoDeRadio(metros)}
          onChange={(e) => onCambiar(radioDePaso(Number(e.target.value)))}
          aria-label="Radio"
          aria-valuetext={textoRadio(metros)}
        />
        <input
          id={id}
          type="number"
          inputMode="numeric"
          min={RADIO_MIN}
          max={RADIO_MAX}
          value={texto ?? metros}
          onChange={(e) => setTexto(e.target.value)}
          onBlur={confirmar}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            confirmar();
          }}
        />
      </div>
    </div>
  );
}

/** Formulario de alta y edición. El mapa edita el mismo borrador. */
export function GeofenceForm({
  geo,
  borrador,
  onListo,
}: {
  geo: GeofencesState;
  borrador: Borrador;
  onListo: () => void;
}) {
  const { cambiar, guardar, borrar, ocupado } = geo;
  const { trucks } = useDashboard();
  const [confirmando, setConfirmando] = useState(false);
  const [direccion, setDireccion] = useState('');
  const [depositos, setDepositos] = useState<Depot[]>([]);
  const nueva = borrador.id === null;
  const conAlertas = borrador.alert_on_exit || borrador.alert_on_enter;

  /* Atajo opcional: si falla, se ubica la zona a mano. */
  useEffect(() => {
    if (!nueva) return;
    let vigente = true;
    listDepots()
      .then((lista) => vigente && setDepositos(lista))
      .catch(() => {});
    return () => {
      vigente = false;
    };
  }, [nueva]);

  const ubicar = (lat: number, lng: number, otros: Partial<Borrador> = {}) =>
    cambiar({ lat, lng, ubicaciones: borrador.ubicaciones + 1, ...otros });

  const elegirCamion = (id: number, elegido: boolean) =>
    cambiar({
      truck_ids: elegido
        ? [...borrador.truck_ids, id]
        : borrador.truck_ids.filter((otro) => otro !== id),
    });

  return (
    <form
      className="geo-form"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void guardar().then((listo) => listo && onListo());
      }}
    >
      <div className="geo-campos">
        <label className="field">
          <span>Nombre</span>
          <input
            type="text"
            value={borrador.name}
            onChange={(e) => cambiar({ name: e.target.value })}
            maxLength={120}
            placeholder="Base Córdoba"
          />
        </label>
        {nueva && (
          <div className="field">
            <span>Buscar dirección (opcional)</span>
            <DestinationInput
              value={direccion}
              onChange={setDireccion}
              onPick={(lugar) => {
                if (lugar) ubicar(lugar.lat, lugar.lng);
              }}
              etiqueta="Buscar dirección de la zona"
              obligatorio={false}
            />
          </div>
        )}
        {depositos.map((d) => (
          <button
            key={d.id}
            type="button"
            className="geo-atajo"
            onClick={() =>
              ubicar(d.lat, d.lng, borrador.name.trim() ? {} : { name: d.name })
            }
          >
            Usar la ubicación de «{d.name}»
          </button>
        ))}
        <Radio metros={borrador.radius_m} onCambiar={(radius_m) => cambiar({ radius_m })} />
        <p className="hint">Tocá el mapa o arrastrá el centro para mover la zona.</p>

        <hr />
        <Interruptor
          activo={borrador.alert_on_exit}
          onCambiar={(alert_on_exit) => cambiar({ alert_on_exit })}
        >
          Marcar como alerta si sale
        </Interruptor>
        <Interruptor
          activo={borrador.alert_on_enter}
          onCambiar={(alert_on_enter) => cambiar({ alert_on_enter })}
        >
          Marcar como alerta si entra
        </Interruptor>
        {conAlertas && (
          <>
            <Interruptor
              activo={borrador.conHorario}
              onCambiar={(conHorario) => cambiar({ conHorario })}
            >
              Sólo en este horario
            </Interruptor>
            {borrador.conHorario && (
              <div className="geo-horas">
                <label className="field">
                  <span>Desde</span>
                  <input
                    type="time"
                    value={borrador.desde}
                    onChange={(e) => cambiar({ desde: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>Hasta</span>
                  <input
                    type="time"
                    value={borrador.hasta}
                    onChange={(e) => cambiar({ hasta: e.target.value })}
                  />
                </label>
              </div>
            )}
          </>
        )}
        <p className="hint">Todas las entradas y salidas quedan guardadas en Movimientos.</p>

        <hr />
        <Interruptor
          activo={borrador.todaLaFlota}
          onCambiar={(todaLaFlota) => cambiar({ todaLaFlota })}
        >
          Vigilar toda la flota
        </Interruptor>
        {!borrador.todaLaFlota && (
          <fieldset className="geo-camiones">
            <legend>Camiones vigilados</legend>
            {trucks.map((t) => (
              <label key={t.id}>
                <input
                  type="checkbox"
                  checked={borrador.truck_ids.includes(t.id)}
                  onChange={(e) => elegirCamion(t.id, e.target.checked)}
                />
                {t.plate}
              </label>
            ))}
          </fieldset>
        )}
        {!nueva && (
          <button type="button" className="geo-borrar" onClick={() => setConfirmando(true)}>
            Borrar geocerca
          </button>
        )}
      </div>

      <div className="geo-pie">
        <button type="submit" className="geo-guardar" disabled={ocupado}>
          {nueva ? 'Crear geocerca' : 'Guardar cambios'}
        </button>
      </div>

      <ConfirmDialog
        abierto={confirmando}
        titulo="¿Borrar esta geocerca?"
        accion="Borrar geocerca"
        ocupado={ocupado}
        onCancelar={() => setConfirmando(false)}
        onConfirmar={() =>
          void borrar().then((listo) => {
            setConfirmando(false);
            if (listo) onListo();
          })
        }
      >
        Se deja de vigilar. Los movimientos ya guardados se conservan.
      </ConfirmDialog>
    </form>
  );
}
