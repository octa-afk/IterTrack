/* Buscador de flota: el del Panel filtra también el mapa; el de Camiones, sólo su tabla. */
export function FleetSearch({ valor, onCambiar }: { valor: string; onCambiar: (q: string) => void }) {
  return (
    <label className="fleet-search">
      <input
        type="search"
        placeholder="Buscar patente o chofer"
        aria-label="Buscar camiones"
        value={valor}
        onChange={(e) => onCambiar(e.target.value)}
      />
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="11" cy="11" r="7" />
        <path d="M21 21l-4.3-4.3" />
      </svg>
    </label>
  );
}
