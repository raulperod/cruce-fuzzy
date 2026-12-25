import { Plus, Trash2 } from "lucide-react";

import type {
  CombinarCondiciones,
  Condicion,
  EfectoDependencia,
  OperadorCondicion,
  ReglaDependencia,
} from "../../tipos/reglas";
import Boton from "../Boton";
import Campo, { CLASE_CAMPO } from "../Campo";
import ControlSegmentado from "../ControlSegmentado";
import EditorPresentacion from "./EditorPresentacion";


const EFECTOS: { valor: EfectoDependencia; texto: string }[] = [
  { valor: "solo_si", texto: "Sólo se puede llenar si…" },
  { valor: "no_si", texto: "No se puede llenar si…" },
  { valor: "obligatoria_si", texto: "Es obligatoria si…" },
];

const OPERADORES: { valor: OperadorCondicion; texto: string }[] = [
  { valor: "igual_a", texto: "es igual a" },
  { valor: "distinto_de", texto: "es distinto de" },
  { valor: "vacia", texto: "está vacía" },
  { valor: "no_vacia", texto: "no está vacía" },
];

interface Props {
  regla: ReglaDependencia;
  /** Todas las columnas del archivo; la propia de la regla no se ofrece. */
  columnas: string[];
  numero: number;
  onCambiar: (regla: ReglaDependencia) => void;
  onQuitar: () => void;
  mensajeIgnorado: boolean;
  coloresIgnorados: boolean;
}

/** Cuándo se puede llenar una columna: según lo que haya en otras. */
export default function EditorDependencia({
  regla,
  columnas,
  numero,
  onCambiar,
  onQuitar,
  mensajeIgnorado,
  coloresIgnorados,
}: Props) {
  const otras = columnas.filter((columna) => columna !== regla.columna);

  function cambiarCondicion(indice: number, cambio: Condicion) {
    onCambiar({
      ...regla,
      condiciones: regla.condiciones.map((condicion, i) => (i === indice ? cambio : condicion)),
    });
  }

  function cambiarOperador(indice: number, operador: OperadorCondicion) {
    const condicion = regla.condiciones[indice];
    const pideValor = operador === "igual_a" || operador === "distinto_de";
    cambiarCondicion(indice, {
      columna: condicion.columna,
      operador,
      valor: pideValor ? (condicion.valor ?? "") : null,
    });
  }

  function anadirCondicion() {
    if (otras.length === 0) return;
    onCambiar({
      ...regla,
      condiciones: [...regla.condiciones, { columna: otras[0], operador: "igual_a", valor: "" }],
    });
  }

  return (
    <div className="space-y-3 rounded-control bg-relleno/50 p-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h4 className="text-sm font-semibold">Dependencia {numero}: cuándo se puede llenar</h4>
        <Boton
          tono="peligro"
          tamano="compacto"
          aria-label={`Quitar dependencia ${numero}`}
          icono={<Trash2 size={14} />}
          onClick={onQuitar}
        >
          Quitar
        </Boton>
      </div>

      <Campo etiqueta="Esta columna…">
        <select
          value={regla.efecto}
          onChange={(evento) =>
            onCambiar({ ...regla, efecto: evento.target.value as EfectoDependencia })
          }
          className={`${CLASE_CAMPO} w-full`}
        >
          {EFECTOS.map((efecto) => (
            <option key={efecto.valor} value={efecto.valor}>
              {efecto.texto}
            </option>
          ))}
        </select>
      </Campo>
      {regla.efecto === "obligatoria_si" && (
        <p className="pie">
          Obligatoria sólo pinta la celda: Excel no avisa de una celda que nadie llenó.
        </p>
      )}

      {regla.condiciones.length > 1 && (
        <ControlSegmentado<CombinarCondiciones>
          etiqueta={`Cómo se combinan las condiciones de la dependencia ${numero}`}
          rotulo="Condiciones"
          valor={regla.combinar}
          onCambio={(combinar) => onCambiar({ ...regla, combinar })}
          opciones={[
            { valor: "todas", etiqueta: "Se cumplen todas" },
            { valor: "alguna", etiqueta: "Basta con una" },
          ]}
        />
      )}

      <ul className="space-y-2">
        {regla.condiciones.map((condicion, indice) => {
          const pideValor = condicion.operador === "igual_a" || condicion.operador === "distinto_de";
          return (
            <li
              // Las condiciones no tienen identidad propia: el índice es su clave.
              key={indice}
              className="grid items-end gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]"
            >
              <Campo etiqueta="Si la columna">
                <select
                  value={condicion.columna}
                  onChange={(evento) =>
                    cambiarCondicion(indice, { ...condicion, columna: evento.target.value })
                  }
                  className={`${CLASE_CAMPO} w-full`}
                >
                  {/* Una columna que ya no está en la lista (de una configuración) se
                      conserva, para no cambiar la condición sin avisar. */}
                  {!otras.includes(condicion.columna) && (
                    <option value={condicion.columna}>{condicion.columna}</option>
                  )}
                  {otras.map((columna) => (
                    <option key={columna} value={columna}>
                      {columna}
                    </option>
                  ))}
                </select>
              </Campo>
              <Campo etiqueta="Condición">
                <select
                  value={condicion.operador}
                  onChange={(evento) =>
                    cambiarOperador(indice, evento.target.value as OperadorCondicion)
                  }
                  className={`${CLASE_CAMPO} w-full`}
                >
                  {OPERADORES.map((operador) => (
                    <option key={operador.valor} value={operador.valor}>
                      {operador.texto}
                    </option>
                  ))}
                </select>
              </Campo>
              {pideValor ? (
                <Campo etiqueta="Valor">
                  <input
                    type="text"
                    maxLength={255}
                    value={condicion.valor ?? ""}
                    onChange={(evento) =>
                      cambiarCondicion(indice, { ...condicion, valor: evento.target.value })
                    }
                    className={`${CLASE_CAMPO} w-full`}
                  />
                </Campo>
              ) : (
                <span aria-hidden />
              )}
              <Boton
                tono="peligro"
                icono={<Trash2 size={14} />}
                disabled={regla.condiciones.length === 1}
                title={
                  regla.condiciones.length === 1
                    ? "Una dependencia necesita al menos una condición"
                    : undefined
                }
                onClick={() =>
                  onCambiar({
                    ...regla,
                    condiciones: regla.condiciones.filter((_, i) => i !== indice),
                  })
                }
              >
                Quitar condición {indice + 1}
              </Boton>
            </li>
          );
        })}
      </ul>

      <Boton
        tono="secundario"
        icono={<Plus size={14} />}
        disabled={otras.length === 0}
        onClick={anadirCondicion}
      >
        Agregar condición
      </Boton>

      <EditorPresentacion
        presentacion={regla.presentacion}
        onCambiar={(presentacion) => onCambiar({ ...regla, presentacion })}
        conColorBloqueada
        mensajeIgnorado={mensajeIgnorado}
        coloresIgnorados={coloresIgnorados}
      />
    </div>
  );
}
