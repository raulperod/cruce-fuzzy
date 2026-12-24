import { useId, useState } from "react";

import ControlSegmentado from "../componentes/ControlSegmentado";
import type { InfoColumna } from "../tipos/api";
import type { ReglaConservar as Regla } from "../tipos/duplicados";

interface Props {
  regla: Regla;
  columnaFecha: string | null;
  columnas: InfoColumna[];
  onCambio: (regla: Regla, columnaFecha: string | null) => void;
  desactivado?: boolean;
}

const AYUDAS: Record<Regla, string> = {
  completa: "La que tiene menos celdas vacías; «S/D», «N/A» y parecidos cuentan como vacías. Si empatan, la primera.",
  primera: "La que está más arriba en el archivo.",
  ultima: "La que está más abajo en el archivo.",
  reciente: "La de fecha mayor en la columna que elija, leída como día/mes. Una fila sin fecha legible pierde.",
};

/** Qué fila se conserva en cada grupo. «La más reciente» no se aplica hasta elegir su
 *  columna: mientras tanto sigue valiendo la regla anterior. */
export default function ReglaConservar({
  regla,
  columnaFecha,
  columnas,
  onCambio,
  desactivado,
}: Props) {
  const [eligiendo, setEligiendo] = useState(false);
  const id = useId();
  const mostrada: Regla = eligiendo ? "reciente" : regla;

  return (
    <div className="flex flex-col items-start gap-3">
      <ControlSegmentado
        etiqueta="Qué fila se conserva"
        opciones={[
          { valor: "completa", etiqueta: "La más completa" },
          { valor: "primera", etiqueta: "La primera" },
          { valor: "ultima", etiqueta: "La última" },
          { valor: "reciente", etiqueta: "La más reciente" },
        ]}
        valor={mostrada}
        onCambio={(valor) => {
          setEligiendo(valor === "reciente" && regla !== "reciente");
          if (valor !== "reciente") onCambio(valor, null);
        }}
        desactivado={desactivado}
      />
      {mostrada === "reciente" && (
        <div className="w-full max-w-sm">
          <label htmlFor={id} className="block text-[0.8125rem] font-medium text-tenue">
            Columna de fecha
          </label>
          <select
            id={id}
            value={eligiendo ? "" : (columnaFecha ?? "")}
            disabled={desactivado}
            onChange={(evento) => {
              if (!evento.target.value) return;
              setEligiendo(false);
              onCambio("reciente", evento.target.value);
            }}
            className="mt-1.5 w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm font-medium"
          >
            <option value="">Seleccione una columna…</option>
            {columnas.map((columna) => (
              <option key={columna.nombre} value={columna.nombre}>
                {columna.nombre}
              </option>
            ))}
          </select>
        </div>
      )}
      <p className="pie">{AYUDAS[mostrada]}</p>
    </div>
  );
}
