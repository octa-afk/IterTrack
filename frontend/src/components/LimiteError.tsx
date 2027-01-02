import { Component, type ReactNode } from 'react';

/* Un fallo en una sección no deja la app en blanco: el lateral y el mapa siguen. */
export class LimiteError extends Component<{ children: ReactNode }, { fallo: boolean }> {
  state = { fallo: false };

  static getDerivedStateFromError() {
    return { fallo: true };
  }

  render() {
    if (!this.state.fallo) return this.props.children;
    return (
      <div className="section-page solo">
        <div className="card hoja">
          <div className="hoja-nada" role="alert">
            <b>No se pudo mostrar esta sección</b>
            <span>Recargá para volver a intentarlo.</span>
            <button type="button" className="hoja-secundario" onClick={() => window.location.reload()}>
              Recargar
            </button>
          </div>
        </div>
      </div>
    );
  }
}
