/*
 * Botón de marca de Google: logo oficial (recortado del paquete de
 * developers.google.com/identity/branding-guidelines), colores y texto. Los
 * estilos están en `styles/base.css`.
 */
interface Props {
  type?: 'button' | 'submit';
  disabled?: boolean;
  onClick?: () => void;
}

export function GoogleButton({ type = 'button', disabled, onClick }: Props) {
  return (
    <button type={type} className="google-btn" disabled={disabled} onClick={onClick}>
      <span className="google-g" aria-hidden="true" />
      Continuar con Google
    </button>
  );
}
