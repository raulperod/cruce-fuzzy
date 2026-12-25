import { Check } from "lucide-react";

import { PASOS } from "../estado/asistente";

interface Paso {
  numero: number;
  titulo: string;
}

interface Props {
  actual: number;
  onIr: (paso: number) => void;
  alcanzable: (paso: number) => boolean;
  /** Los pasos a mostrar; por defecto los del asistente de cruce. */
  pasos?: Paso[];
  /** El paso actual ya está hecho (p. ej. «Aplicado»): lleva marca, no número. */
  actualHecho?: boolean;
}

/** Dónde estoy, dónde puedo ir: cada paso es un círculo numerado que pasa a
 *  una marca azul al completarse, unidos por una línea que se llena. Los
 *  pasos ya alcanzados admiten un clic para volver. */
export default function IndicadorPasos({
  actual,
  onIr,
  alcanzable,
  pasos = PASOS,
  actualHecho = false,
}: Props) {
  return (
    <nav aria-label="Progreso del asistente">
      <ol className="flex items-center">
        {pasos.map((paso, indice) => {
          const completado = paso.numero < actual || (actualHecho && paso.numero === actual);
          const activo = paso.numero === actual;
          const accesible = alcanzable(paso.numero);

          return (
            <li
              key={paso.numero}
              className={`flex items-center ${indice < pasos.length - 1 ? "flex-auto" : ""}`}
            >
              <button
                type="button"
                onClick={() => accesible && onIr(paso.numero)}
                disabled={!accesible}
                aria-current={activo ? "step" : undefined}
                className="pulsable group flex shrink-0 items-center gap-1.5 rounded-full py-1 pr-1 text-nota whitespace-nowrap sm:gap-2 sm:pr-2 disabled:cursor-default max-sm:py-2.5"
              >
                <span
                  className={`flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums transition-colors duration-200 ${
                    completado && !activo
                      ? "bg-acento-solido text-sobre-acento"
                      : activo
                        ? "bg-acento-solido text-sobre-acento ring-4 ring-acento-suave"
                        : accesible
                          ? "bg-relleno text-tinta group-hover:bg-borde"
                          : "bg-relleno text-tenue"
                  }`}
                >
                  {completado ? <Check size={13} strokeWidth={3} /> : paso.numero}
                </span>
                {/* En pantallas estrechas sólo cabe el nombre del paso actual. */}
                <span
                  className={`${activo ? "inline" : "sr-only sm:not-sr-only sm:inline"} ${
                    activo
                      ? "font-semibold text-tinta"
                      : accesible
                        ? "text-tenue group-hover:text-tinta"
                        : "text-tenue"
                  }`}
                >
                  {paso.titulo}
                </span>
                {completado && <span className="sr-only"> (completado)</span>}
              </button>

              {indice < pasos.length - 1 && (
                <span
                  aria-hidden
                  className="mx-1 h-0.5 min-w-2 flex-1 sm:mx-2 sm:min-w-4 overflow-hidden rounded-full bg-relleno"
                >
                  <span
                    className={`block h-full origin-left rounded-full bg-acento transition-transform duration-300 ease-resorte motion-reduce:transition-none ${
                      completado ? "scale-x-100" : "scale-x-0"
                    }`}
                  />
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
