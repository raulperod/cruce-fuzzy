import { tipoLegible } from "../servicios/formato";
import type { InfoColumna } from "../tipos/api";
import Boton from "./Boton";
import Tarjeta from "./Tarjeta";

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
    <Tarjeta
      titulo={titulo}
      descripcion={`${seleccionadas.length} de ${columnas.length} seleccionadas`}
      accion={
        <Boton
          tono="sutil"
          tamano="compacto"
          onClick={() => onCambio(todas ? [] : columnas.map((columna) => columna.nombre))}
          disabled={desactivado}
        >
          {todas ? "Ninguna" : "Todas"}
        </Boton>
      }
    >
      <ul className="-mx-3 -mt-3 -mb-3 max-h-72 overflow-y-auto">
        {columnas.map((columna) => {
          const marcada = seleccionadas.includes(columna.nombre);
          return (
            <li key={columna.nombre}>
              <label className="flex cursor-pointer items-center gap-3 rounded-control px-3 py-2 text-sm hover:bg-relleno/70">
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
    </Tarjeta>
  );
}
