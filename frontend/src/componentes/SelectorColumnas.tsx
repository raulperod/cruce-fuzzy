import { tipoLegible } from "../servicios/formato";
import type { InfoColumna } from "../tipos/api";

interface Props {
  titulo: string;
  columnas: InfoColumna[];
  seleccionadas: string[];
  onCambio: (seleccionadas: string[]) => void;
  /** Se ve, pero no se puede cambiar (p. ej. mientras se prepara una descarga). */
  desactivado?: boolean;
}

export default function SelectorColumnas({
  titulo,
  columnas,
  seleccionadas,
  onCambio,
  desactivado = false,
}: Props) {
  const todas = columnas.length > 0 && seleccionadas.length === columnas.length;

  function alternar(nombre: string) {
    onCambio(
      seleccionadas.includes(nombre)
        ? seleccionadas.filter((columna) => columna !== nombre)
        : // Se conserva el orden original del archivo, no el de marcado.
          columnas.map((columna) => columna.nombre).filter(
            (columna) => columna === nombre || seleccionadas.includes(columna),
          ),
    );
  }

  return (
    <div className="rounded-(--radius-tarjeta) bg-superficie">
      <header className="flex items-center justify-between gap-3 px-5 pt-4 pb-2">
        <div>
          <h3 className="titular">{titulo}</h3>
          <p className="pie tabular-nums">
            {seleccionadas.length} de {columnas.length} seleccionadas
          </p>
        </div>
        <button
          type="button"
          onClick={() => onCambio(todas ? [] : columnas.map((columna) => columna.nombre))}
          disabled={desactivado}
          className="pulsable rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
        >
          {todas ? "Ninguna" : "Todas"}
        </button>
      </header>

      <ul className="max-h-72 overflow-y-auto px-2 pb-2">
        {columnas.map((columna) => {
          const marcada = seleccionadas.includes(columna.nombre);
          return (
            <li key={columna.nombre}>
              <label className="flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors hover:bg-relleno/70">
                <input
                  type="checkbox"
                  checked={marcada}
                  onChange={() => alternar(columna.nombre)}
                  disabled={desactivado}
                />
                <span className="min-w-0 flex-1 truncate">{columna.nombre}</span>
                <span className="pie shrink-0">{tipoLegible(columna.tipo)}</span>
              </label>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
