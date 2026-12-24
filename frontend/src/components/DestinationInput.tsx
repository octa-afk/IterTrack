import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { suggestDestinations, type DestinationSuggestion } from '../api/destinations';
import { resaltar } from '../lib/resaltar';
import { useCerrarConAtras } from '../lib/useCerrarConAtras';

/*
 * Campo Destino con sugerencias de lugares reales de OpenStreetMap (a través de
 * `GET /destinations/suggest`). Se puede escribir cualquier dirección: si no se
 * elige una sugerencia, el destino se ubica después como siempre. Al elegir
 * una, el viaje viaja con su coordenada y no hace falta geocodificar.
 *
 * Combobox accesible: flechas para recorrer, Enter para elegir, Esc para cerrar.
 */
const ESPERA_MS = 200;
/* Consultas ya hechas: al borrar o repetir un prefijo la lista aparece al instante. */
const recientes = new Map<string, DestinationSuggestion[]>();
const MINIMO = 3;

interface Props {
  value: string;
  onChange: (texto: string) => void;
  /** Sugerencia elegida, o `null` cuando el texto se edita a mano. */
  onPick: (sugerencia: DestinationSuggestion | null) => void;
  /** Nombre accesible del campo. */
  etiqueta?: string;
  /** `false` cuando la dirección es sólo una ayuda para completar otro dato. */
  obligatorio?: boolean;
}

/** Texto con en negrita sólo lo que coincide con lo escrito (tolera errores de tipeo). */
function Marcado({ texto, consulta }: { texto: string; consulta: string }) {
  return (
    <>
      {resaltar(texto, consulta).map((tramo, i) =>
        tramo.coincide ? <b key={i}>{tramo.texto}</b> : <span key={i}>{tramo.texto}</span>,
      )}
    </>
  );
}

export function DestinationInput({
  value,
  onChange,
  onPick,
  etiqueta = 'Destino',
  obligatorio = true,
}: Props) {
  const [opciones, setOpciones] = useState<DestinationSuggestion[]>([]);
  const [abierto, setAbierto] = useState(false);
  const [activa, setActiva] = useState(-1);
  const [buscando, setBuscando] = useState(false);
  const ultimaElegida = useRef<string | null>(null);
  const id = useId();

  useEffect(() => {
    const texto = value.trim();
    // Lo que acaba de elegirse del listado no se vuelve a buscar.
    if (texto.length < MINIMO || texto === ultimaElegida.current) {
      return;
    }
    const clave = texto.toLowerCase();
    const guardadas = recientes.get(clave);
    const control = new AbortController();
    const espera = window.setTimeout(async () => {
      if (guardadas) {
        setOpciones(guardadas);
        setActiva(-1);
        setAbierto(guardadas.length > 0);
        return;
      }
      setBuscando(true);
      try {
        const encontradas = await suggestDestinations(texto, control.signal);
        if (control.signal.aborted) return;
        if (encontradas.length) {
          if (recientes.size >= 100) recientes.delete(recientes.keys().next().value as string);
          recientes.set(clave, encontradas);
        }
        setOpciones(encontradas);
        setActiva(-1);
        setAbierto(encontradas.length > 0);
      } catch {
        if (!control.signal.aborted) setOpciones([]);
      } finally {
        if (!control.signal.aborted) setBuscando(false);
      }
    }, guardadas ? 0 : ESPERA_MS);
    return () => {
      window.clearTimeout(espera);
      control.abort();
    };
  }, [value]);

  const elegir = (opcion: DestinationSuggestion) => {
    ultimaElegida.current = opcion.label.trim();
    onChange(opcion.label);
    onPick(opcion);
    setAbierto(false);
    setOpciones([]);
  };

  const alTeclear = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Escape') {
      // Sin esto, el mismo Esc cerraría además la capa de abajo en móvil.
      if (hayLista) e.preventDefault();
      setAbierto(false);
      return;
    }
    if (!abierto || !opciones.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiva((i) => (i + 1) % opciones.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiva((i) => (i <= 0 ? opciones.length - 1 : i - 1));
    } else if (e.key === 'Enter' && activa >= 0) {
      e.preventDefault();
      elegir(opciones[activa]);
    }
  };

  const hayLista = abierto && opciones.length > 0;
  useCerrarConAtras(hayLista, () => setAbierto(false));

  return (
    <div className="dest">
      <input
        value={value}
        onChange={(e) => {
          ultimaElegida.current = null;
          onChange(e.target.value);
          onPick(null);
          if (e.target.value.trim().length < MINIMO) {
            setOpciones([]);
            setAbierto(false);
          }
        }}
        onKeyDown={alTeclear}
        onFocus={() => opciones.length > 0 && setAbierto(true)}
        onBlur={() => window.setTimeout(() => setAbierto(false), 120)}
        placeholder="Av. Colón 1234, Córdoba"
        aria-label={etiqueta}
        role="combobox"
        aria-expanded={hayLista}
        aria-controls={`${id}-lista`}
        aria-autocomplete="list"
        aria-activedescendant={activa >= 0 ? `${id}-op-${activa}` : undefined}
        autoComplete="off"
        required={obligatorio}
        minLength={obligatorio ? 3 : undefined}
      />
      {buscando && <span className="dest-busca" role="status" aria-label="Buscando lugares" />}
      {hayLista && (
        <ul id={`${id}-lista`} className="dest-lista" role="listbox" aria-label="Lugares sugeridos">
          {opciones.map((opcion, i) => (
            <li
              key={`${opcion.lat},${opcion.lng},${opcion.label}`}
              id={`${id}-op-${i}`}
              role="option"
              aria-selected={i === activa}
              onMouseDown={(e) => {
                e.preventDefault();
                elegir(opcion);
              }}
              onMouseEnter={() => setActiva(i)}
            >
              <span className="dest-main">
                <Marcado texto={opcion.primary || opcion.label} consulta={value} />
              </span>
              {opcion.secondary && (
                <span className="dest-sub">
                  <Marcado texto={opcion.secondary} consulta={value} />
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
