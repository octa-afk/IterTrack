/* Selector de píldoras: una opción elegida sobre un riel, igual en todas las secciones. */
export function Pildoras<T extends string>({
  etiqueta,
  opciones,
  valor,
  onElegir,
  clase,
}: {
  etiqueta: string;
  opciones: readonly { value: T; label: string }[];
  valor: T;
  onElegir: (valor: T) => void;
  clase?: string;
}) {
  return (
    <div className={`pildoras${clase ? ` ${clase}` : ''}`} role="group" aria-label={etiqueta}>
      {opciones.map((opcion) => (
        <button
          key={opcion.value}
          type="button"
          aria-pressed={valor === opcion.value}
          onClick={() => onElegir(opcion.value)}
        >
          {opcion.label}
        </button>
      ))}
    </div>
  );
}
