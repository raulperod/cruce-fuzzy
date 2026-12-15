import { Plus } from "lucide-react";
import { useState } from "react";

import {
  PRESENTACION_INICIAL,
  type Regla,
  type ReglaDependencia,
  type ReglaValores,
} from "../tipos/reglas";
import Alerta from "./Alerta";
import Boton from "./Boton";
import Etiqueta from "./Etiqueta";
import EditorDependencia from "./reglas/EditorDependencia";
import EditorReglaValores from "./reglas/EditorReglaValores";
import { CLASE_CAMPO } from "./reglas/campos";

interface Props {
  /** Las columnas del archivo, en su orden. */
  columnas: string[];
  reglas: Regla[];
  columnasCaptura: string[];
  onCambiar: (reglas: Regla[], columnasCaptura: string[]) => void;
  /** Lo que el servidor avisó al revisar las reglas (no impide seguir). */
  avisos?: string[];
  /** El error del servidor sobre las reglas; su mensaje ya dice la columna. */
  error?: string;
  /** Se ve, pero no se puede cambiar (p. ej. mientras se genera la descarga). */
  desactivado?: boolean;
}

/** Los índices de las reglas de una columna en el orden de Excel: la de valores
 *  y, después, las de dependencia como se pusieron. Es el orden del servidor
 *  (`reglas_validacion.planificar`): los colores son los de la primera y el
 *  mensaje, el de la primera que valida (véase `reglaDelMensaje`). */
function ordenDeColumna(reglas: Regla[], columna: string): number[] {
  const indices = reglas.flatMap((regla, indice) => (regla.columna === columna ? [indice] : []));
  return [
    ...indices.filter((i) => reglas[i].clase === "valores"),
    ...indices.filter((i) => reglas[i].clase === "dependencia"),
  ];
}

/** La regla cuyo mensaje usa Excel, como la elige el servidor: la primera que
 *  valida (una «obligatoria si» no valida); si ninguna, la primera a secas. */
function reglaDelMensaje(reglas: Regla[], orden: number[]): number | undefined {
  const validan = orden.filter((i) => {
    const regla = reglas[i];
    return !(regla.clase === "dependencia" && regla.efecto === "obligatoria_si");
  });
  return validan[0] ?? orden[0];
}

/** Editor de las reglas de captura: qué se puede escribir en cada columna y
 *  cuándo se puede llenar. Es controlado: sólo recuerda qué columnas sin reglas
 *  se abrieron. Lo comparten la tarea y «Separar». */
export default function EditorReglas({
  columnas,
  reglas,
  columnasCaptura,
  onCambiar,
  avisos = [],
  error,
  desactivado = false,
}: Props) {
  const [abiertas, setAbiertas] = useState<string[]>([]);

  const visibles = columnas.filter(
    (columna) =>
      abiertas.includes(columna) ||
      columnasCaptura.includes(columna) ||
      reglas.some((regla) => regla.columna === columna),
  );
  const sinMostrar = columnas.filter((columna) => !visibles.includes(columna));

  function cambiarRegla(indice: number, nueva: Regla) {
    onCambiar(
      reglas.map((regla, i) => (i === indice ? nueva : regla)),
      columnasCaptura,
    );
  }

  function quitarRegla(indice: number) {
    onCambiar(
      reglas.filter((_, i) => i !== indice),
      columnasCaptura,
    );
  }

  function alternarCaptura(columna: string, marcada: boolean) {
    onCambiar(
      reglas,
      marcada
        ? // Se conserva el orden del archivo, no el de marcado.
          columnas.filter((c) => c === columna || columnasCaptura.includes(c))
        : columnasCaptura.filter((c) => c !== columna),
    );
  }

  function anadirValores(columna: string) {
    const nueva: ReglaValores = {
      clase: "valores",
      columna,
      tipo: "lista",
      valores: [],
      presentacion: { ...PRESENTACION_INICIAL },
    };
    onCambiar([...reglas, nueva], columnasCaptura);
  }

  function anadirDependencia(columna: string) {
    const otra = columnas.find((c) => c !== columna);
    if (otra === undefined) return;
    const nueva: ReglaDependencia = {
      clase: "dependencia",
      columna,
      efecto: "solo_si",
      condiciones: [{ columna: otra, operador: "igual_a", valor: "" }],
      combinar: "todas",
      presentacion: { ...PRESENTACION_INICIAL },
    };
    onCambiar([...reglas, nueva], columnasCaptura);
  }

  return (
    <div className="space-y-4">
      {error && <Alerta tono="error">{error}</Alerta>}
      {avisos.length > 0 && (
        <Alerta tono="aviso" titulo="Antes de seguir">
          <ul className="list-disc space-y-1 pl-4">
            {avisos.map((aviso, indice) => (
              <li key={indice}>{aviso}</li>
            ))}
          </ul>
        </Alerta>
      )}

      {visibles.length === 0 && (
        <p className="pie">
          Todavía no hay reglas. Elija una columna para empezar a ponerle reglas.
        </p>
      )}

      <ul className="space-y-4">
        {visibles.map((columna) => {
          const orden = ordenDeColumna(reglas, columna);
          const tieneValores = orden.some((i) => reglas[i].clase === "valores");
          const delMensaje = reglaDelMensaje(reglas, orden);
          const esCaptura = columnasCaptura.includes(columna);
          let numeroDependencia = 0;
          return (
            <li key={columna} className="space-y-3 rounded-(--radius-tarjeta) bg-superficie p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex min-w-0 items-center gap-2">
                  <h3 className="titular [overflow-wrap:anywhere]">{columna}</h3>
                  {esCaptura && <Etiqueta tono="acento">Captura</Etiqueta>}
                </div>
                <label className="flex cursor-pointer items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={esCaptura}
                    disabled={desactivado}
                    onChange={(evento) => alternarCaptura(columna, evento.target.checked)}
                  />
                  Columna de captura
                </label>
              </div>

              <fieldset disabled={desactivado} className="space-y-3">
                {orden.map((indice, posicion) => {
                  const regla = reglas[indice];
                  if (regla.clase === "valores") {
                    return (
                      <EditorReglaValores
                        key={indice}
                        regla={regla}
                        onCambiar={(nueva) => cambiarRegla(indice, nueva)}
                        onQuitar={() => quitarRegla(indice)}
                        mensajeIgnorado={indice !== delMensaje}
                      />
                    );
                  }
                  numeroDependencia += 1;
                  return (
                    <EditorDependencia
                      key={indice}
                      regla={regla}
                      columnas={columnas}
                      numero={numeroDependencia}
                      onCambiar={(nueva) => cambiarRegla(indice, nueva)}
                      onQuitar={() => quitarRegla(indice)}
                      mensajeIgnorado={indice !== delMensaje}
                      coloresIgnorados={posicion > 0}
                    />
                  );
                })}

                <div className="flex flex-wrap gap-2">
                  <Boton
                    tono="secundario"
                    icono={<Plus size={14} />}
                    disabled={tieneValores}
                    title={
                      tieneValores ? "Una columna sólo puede llevar una regla de valores" : undefined
                    }
                    onClick={() => anadirValores(columna)}
                  >
                    Agregar regla de valores
                  </Boton>
                  <Boton
                    tono="secundario"
                    icono={<Plus size={14} />}
                    disabled={columnas.length < 2}
                    onClick={() => anadirDependencia(columna)}
                  >
                    Agregar dependencia
                  </Boton>
                </div>
              </fieldset>
            </li>
          );
        })}
      </ul>

      {sinMostrar.length > 0 && (
        <label className="block text-[0.8125rem]">
          <span className="font-medium text-tenue">Agregar reglas a otra columna</span>
          <select
            value=""
            disabled={desactivado}
            onChange={(evento) => {
              if (evento.target.value) setAbiertas([...abiertas, evento.target.value]);
            }}
            className={`${CLASE_CAMPO} mt-1`}
          >
            <option value="">Elija una columna…</option>
            {sinMostrar.map((columna) => (
              <option key={columna} value={columna}>
                {columna}
              </option>
            ))}
          </select>
        </label>
      )}
    </div>
  );
}
