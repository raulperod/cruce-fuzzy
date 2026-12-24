import { Loader2, Rows3 } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { ErrorApi } from "../servicios/api";
import type { InfoArchivo, PrimerasFilas } from "../tipos/api";
import Alerta from "./Alerta";
import Boton from "./Boton";

interface Props {
  info: InfoArchivo;
  /** Se está releyendo el archivo. */
  cargando: boolean;
  /** Por qué no se puede cambiar ahora; sin él, sí se puede. */
  impedimento?: string;
  pedir: () => Promise<PrimerasFilas>;
  onUsar: (fila: number) => void;
}

/** En qué fila están los nombres de las columnas, y cómo cambiarla. */
export default function FilaNombres({ info, cargando, impedimento, pedir, onUsar }: Props) {
  const [abierto, setAbierto] = useState(false);
  // Al llegar otra lectura (otra fila, otra hoja u otro archivo) se cierra. Si no se
  // pudo cambiar, la lectura es la misma y la tabla sigue abierta para elegir otra.
  useEffect(() => setAbierto(false), [info]);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span>
          <span className="text-tenue">Nombres de las columnas:</span>{" "}
          <span className="font-medium">fila {info.fila_cabecera}</span>
        </span>
        {!abierto && !impedimento && (
          <button
            type="button"
            disabled={cargando}
            onClick={() => setAbierto(true)}
            className="pulsable flex items-center gap-1.5 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno disabled:text-tenue"
          >
            <Rows3 size={13} />
            Cambiar la fila
          </button>
        )}
        {impedimento && <span className="pie">{impedimento}</span>}
      </div>
      {abierto && (
        <Elegir
          key={info.hoja_activa ?? ""}
          actual={info.fila_cabecera}
          cargando={cargando}
          pedir={pedir}
          onUsar={onUsar}
          onCancelar={() => setAbierto(false)}
        />
      )}
    </div>
  );
}

function Elegir({
  actual,
  cargando,
  pedir,
  onUsar,
  onCancelar,
}: {
  actual: number;
  cargando: boolean;
  pedir: () => Promise<PrimerasFilas>;
  onUsar: (fila: number) => void;
  onCancelar: () => void;
}) {
  const grupo = useId();
  const [primeras, setPrimeras] = useState<PrimerasFilas | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elegida, setElegida] = useState(actual);

  // Sólo al abrir: «pedir» es otra función en cada dibujo, pero pide lo mismo.
  useEffect(() => {
    let vigente = true;
    pedir()
      .then((respuesta) => vigente && setPrimeras(respuesta))
      .catch((fallo) => {
        if (!vigente) return;
        setError(
          fallo instanceof ErrorApi ? fallo.message : "No se pudieron leer las primeras filas.",
        );
      });
    return () => {
      vigente = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <fieldset className="flex min-w-0 flex-col gap-3 rounded-xl border border-borde bg-elevada p-4">
      <legend className="sr-only">Fila de los nombres de las columnas</legend>
      <p className="pie">
        Elija la fila que tiene los nombres de las columnas. Lo de encima no se usa como dato, y los
        datos empiezan en la siguiente.
      </p>
      {error && <Alerta tono="error">{error}</Alerta>}
      {!primeras && !error && (
        <p className="flex items-center gap-2 text-sm text-tenue">
          <Loader2 size={15} className="animate-spin" />
          Leyendo las primeras filas…
        </p>
      )}
      {primeras && (
        <>
          <div className="relative max-h-96 overflow-auto rounded-xl border border-borde">
            <table className="w-full border-collapse text-left text-[0.8125rem]">
              <tbody>
                {primeras.filas.map((fila, indice) => {
                  const numero = indice + 1;
                  const vacia = fila.every((valor) => valor === null);
                  return (
                    <tr
                      key={numero}
                      className={`border-b border-borde last:border-0 ${numero === elegida ? "bg-acento-suave font-medium" : ""}`}
                    >
                      <th scope="row" className="px-3 py-1.5 font-normal whitespace-nowrap">
                        <label className="flex cursor-pointer items-center gap-2 tabular-nums">
                          <input
                            type="radio"
                            name={grupo}
                            checked={numero === elegida}
                            disabled={vacia || cargando}
                            onChange={() => setElegida(numero)}
                          />
                          Fila {numero}
                          {vacia && <span className="text-tenue">vacía</span>}
                        </label>
                      </th>
                      {fila.map((valor, columna) => (
                        <td
                          key={columna}
                          className="max-w-[14rem] truncate px-3 py-1.5"
                          title={valor ?? undefined}
                        >
                          {valor}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {primeras.columnas_fuera > 0 && (
            <p className="pie">
              {primeras.columnas_fuera === 1
                ? "Hay una columna más a la derecha."
                : `Hay ${primeras.columnas_fuera} columnas más a la derecha.`}
            </p>
          )}
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <Boton
          type="button"
          // El segundo clic de un doble clic pediría lo mismo otra vez.
          onClick={(evento) => evento.detail < 2 && onUsar(elegida)}
          cargando={cargando}
          disabled={!primeras || elegida === actual}
        >
          Usar la fila {elegida}
        </Boton>
        <Boton type="button" tono="sutil" onClick={onCancelar} disabled={cargando}>
          Cancelar
        </Boton>
      </div>
    </fieldset>
  );
}
