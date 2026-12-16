import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, clearToken } from '../api/client';
import { createDepot, listDepots, updateDepot } from '../api/destinations';
import type { Depot, DepotPayload } from '../api/types';
import { useDashboard } from '../state/useDashboard';
import { DestinationInput } from './DestinationInput';
import { Toast } from './Toast';

/*
 * «Depósito»: de dónde salen los camiones. Sólo para el administrador de la
 * organización. Se ofrece crear uno sólo si no hay ninguno: con uno solo, los
 * viajes lo toman automáticamente.
 */
const RADIO_POR_DEFECTO = 150;

/** Lee un par "lat, lng" como se copia de un mapa; `null` si no es válido. */
function leerCoordenadas(texto: string): { lat: number; lng: number } | null {
  const partes = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/.exec(texto);
  if (!partes) return null;
  const lat = Number(partes[1]);
  const lng = Number(partes[2]);
  return Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? { lat, lng } : null;
}

export function DepotSection({ cardClass }: { cardClass: string }) {
  const { role } = useDashboard();
  return role === 'org_admin' ? <Depositos cardClass={cardClass} /> : null;
}

function Depositos({ cardClass }: { cardClass: string }) {
  const navigate = useNavigate();
  const [depositos, setDepositos] = useState<Depot[] | null>(null);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');

  const fallar = (fallo: unknown, porDefecto: string) => {
    if (fallo instanceof ApiError && fallo.status === 401) {
      clearToken();
      navigate('/');
      return;
    }
    setError(fallo instanceof ApiError ? fallo.message : porDefecto);
  };

  useEffect(() => {
    let vigente = true;
    listDepots()
      .then((lista) => {
        if (vigente) setDepositos(lista);
      })
      .catch((fallo: unknown) => {
        if (vigente) fallar(fallo, 'No se pudo cargar el depósito');
      });
    return () => {
      vigente = false;
    };
    // Sólo al montar.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const guardar = async (actual: Depot | null, datos: DepotPayload) => {
    setError('');
    setAviso('');
    try {
      if (!actual) {
        const creado = await createDepot(datos);
        setDepositos([creado]);
        setAviso('Depósito creado.');
        return;
      }
      const cambios: Partial<DepotPayload> = {
        ...(datos.name !== actual.name ? { name: datos.name } : {}),
        ...(datos.lat !== actual.lat || datos.lng !== actual.lng
          ? { lat: datos.lat, lng: datos.lng }
          : {}),
        ...(datos.radius_m !== actual.radius_m ? { radius_m: datos.radius_m } : {}),
      };
      const actualizado = await updateDepot(actual.id, cambios);
      setDepositos((lista) => lista?.map((d) => (d.id === actualizado.id ? actualizado : d)) ?? null);
      setAviso('Depósito guardado.');
    } catch (fallo) {
      fallar(fallo, 'No se pudo guardar el depósito');
    }
  };

  return (
    <>
      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <div className={cardClass}>
        <div className="card-h">
          <h3>Depósito</h3>
        </div>
        {depositos?.length === 0 && (
          <FormDeposito deposito={null} onGuardar={guardar} onError={setError} />
        )}
        {depositos?.map((deposito) => (
          <FormDeposito key={deposito.id} deposito={deposito} onGuardar={guardar} onError={setError} />
        ))}
      </div>
    </>
  );
}

interface FormProps {
  /** `null` = alta. */
  deposito: Depot | null;
  onGuardar: (actual: Depot | null, datos: DepotPayload) => Promise<void>;
  onError: (mensaje: string) => void;
}

function FormDeposito({ deposito, onGuardar, onError }: FormProps) {
  const [nombre, setNombre] = useState(deposito?.name ?? '');
  const [direccion, setDireccion] = useState('');
  const [coordenadas, setCoordenadas] = useState(
    deposito ? `${deposito.lat}, ${deposito.lng}` : '',
  );
  const [radio, setRadio] = useState(String(deposito?.radius_m ?? RADIO_POR_DEFECTO));
  const [enviando, setEnviando] = useState(false);

  const punto = leerCoordenadas(coordenadas);
  const sinCambios =
    deposito !== null &&
    nombre.trim() === deposito.name &&
    punto?.lat === deposito.lat &&
    punto?.lng === deposito.lng &&
    Number(radio) === deposito.radius_m;

  const enviar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!punto) {
      onError('Las coordenadas van como "latitud, longitud". Ej.: -31.4201, -64.1888');
      return;
    }
    setEnviando(true);
    await onGuardar(deposito, { name: nombre.trim(), ...punto, radius_m: Number(radio) });
    setEnviando(false);
  };

  return (
    <form className="trip-form deposito-form" onSubmit={enviar}>
      <label className="field">
        <span>Nombre</span>
        <input
          value={nombre}
          onChange={(e) => setNombre(e.target.value)}
          minLength={2}
          maxLength={120}
          required
        />
      </label>
      <div className="field">
        <span>Buscar dirección (opcional)</span>
        <DestinationInput
          value={direccion}
          onChange={setDireccion}
          onPick={(sugerencia) => {
            if (sugerencia) setCoordenadas(`${sugerencia.lat}, ${sugerencia.lng}`);
          }}
          etiqueta="Buscar dirección del depósito"
          obligatorio={false}
        />
      </div>
      <label className="field">
        <span>Coordenadas</span>
        <input
          value={coordenadas}
          onChange={(e) => setCoordenadas(e.target.value)}
          placeholder="-31.4201, -64.1888"
          required
        />
      </label>
      <span className="hint">
        Elegí una dirección sugerida para completarlas, o pegá "latitud, longitud" desde un mapa.
      </span>
      <label className="field">
        <span>Radio en metros</span>
        <input
          type="number"
          inputMode="numeric"
          min={10}
          max={5000}
          step={1}
          value={radio}
          onChange={(e) => setRadio(e.target.value)}
          required
        />
      </label>
      <span className="hint">
        Cuando el camión entra en este radio, su viaje pasa a "en curso".
      </span>
      <button type="submit" className="btn-primary" disabled={enviando || sinCambios}>
        {deposito ? 'Guardar depósito' : 'Crear depósito'}
      </button>
    </form>
  );
}
