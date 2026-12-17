import { useTema } from '../lib/tema';

/*
 * Botón claro/oscuro. Muestra el ícono del tema al que se pasa (luna en claro,
 * sol en oscuro) y lo anuncia como interruptor.
 */
export function ThemeToggle({ className = 'tema-btn' }: { className?: string }) {
  const { tema, alternar } = useTema();
  const aOscuro = tema === 'light';
  const etiqueta = aOscuro ? 'Cambiar a tema oscuro' : 'Cambiar a tema claro';
  return (
    <button
      type="button"
      className={className}
      onClick={alternar}
      title={etiqueta}
      aria-label={etiqueta}
      aria-pressed={tema === 'dark'}
    >
      {aOscuro ? (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} aria-hidden="true">
          <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4" />
        </svg>
      )}
    </button>
  );
}
