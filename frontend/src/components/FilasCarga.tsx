/* Filas de espera de una tabla: ocupan el lugar de los datos mientras llegan. */
export function FilasCarga({ columnas, filas = 5 }: { columnas: number; filas?: number }) {
  return Array.from({ length: filas }, (_, fila) => (
    <tr key={fila} className="fila-carga" aria-hidden="true">
      {Array.from({ length: columnas }, (_, columna) => (
        <td key={columna}>
          <span className="hueso" style={{ width: `${55 + ((fila * 2 + columna * 3) % 4) * 10}%` }} />
        </td>
      ))}
    </tr>
  ));
}
