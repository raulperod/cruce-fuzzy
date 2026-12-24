import { Loader2 } from "lucide-react";

import { duracion, numero } from "../servicios/formato";
import type { Progreso } from "../tipos/api";

const FASES: Record<string, string> = {
  "en cola": "En cola",
  preparando: "Preparando y agrupando valores repetidos",
  preparando_descarga: "Preparando el archivo…",
  comparando: "Comparando",
  revisando: "Revisando columnas",
  resolviendo: "Resolviendo coincidencias",
  agrupando: "Agrupando filas",
  generando: "Generando archivos",
  comprimiendo: "Comprimiendo en un .zip",
  abriendo: "Abriendo el archivo…",
  calculando: "Calculando los cambios",
  guardando: "Guardando…",
  escribiendo: "Escribiendo",
  terminado: "Terminado",
};

/** Fases sin cuenta que dar: abrir o guardar un libro, o preparar una descarga
 *  (`preparando_descarga`, que el servidor escribe de una vez), es un solo paso
 *  de duración desconocida. Mostrar «0 de 1» o una estimación sería inventar. */
const SIN_CUENTA = new Set(["en cola", "abriendo", "guardando", "preparando_descarga"]);

interface Props {
  progreso: Progreso | null;
  /** Qué representan «procesadas»/«totales»: valores comparados, archivos... */
  etiquetaProcesadas?: string;
}

export default function BarraProgreso({
  progreso,
  etiquetaProcesadas = "Valores procesados",
}: Props) {
  const porcentaje = progreso?.porcentaje ?? 0;
  const fase = progreso ? (FASES[progreso.fase] ?? progreso.fase) : "Iniciando";
  const conCuenta = progreso !== null && !SIN_CUENTA.has(progreso.fase);

  return (
    <div className="rounded-(--radius-tarjeta) bg-superficie p-5">
      <div className="flex items-center justify-between gap-4">
        {/* Se anuncia cada cambio de fase («Comparando», «Resolviendo»…), no
            cada punto porcentual: eso sería ruido. */}
        <p aria-live="polite" className="flex items-center gap-2 text-sm font-medium text-tinta">
          <Loader2 size={15} aria-hidden className="animate-spin text-tenue" />
          {fase}
        </p>
        <p className="cifra text-lg font-semibold text-tinta">
          {porcentaje.toFixed(0)}
          <span className="text-sm font-medium text-tenue"> %</span>
        </p>
      </div>

      <div
        className="mt-3 h-1 overflow-hidden rounded-full bg-relleno"
        role="progressbar"
        aria-label={fase}
        aria-valuenow={Math.round(porcentaje)}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        {/* Se escala en vez de cambiar el ancho: el navegador no recalcula la
            maqueta en cada paso del avance. */}
        <div
          className="h-full origin-left rounded-full bg-acento transition-transform duration-500 ease-resorte"
          style={{ transform: `scaleX(${Math.max(porcentaje, 2) / 100})` }}
        />
      </div>

      <dl className="pie mt-3 flex flex-wrap gap-x-6 gap-y-1">
        {conCuenta && progreso.totales > 0 && (
          <div className="flex gap-1.5">
            <dt>{etiquetaProcesadas}</dt>
            <dd className="font-medium text-tinta tabular-nums">
              {numero(progreso.procesadas)} de {numero(progreso.totales)}
            </dd>
          </div>
        )}
        <div className="flex gap-1.5">
          <dt>Transcurrido</dt>
          <dd className="font-medium text-tinta tabular-nums">
            {duracion(progreso?.segundos_transcurridos ?? 0)}
          </dd>
        </div>
        {conCuenta && progreso.segundos_restantes != null && (
          <div className="flex gap-1.5">
            <dt>Quedan unos</dt>
            <dd className="font-medium text-tinta tabular-nums">
              {duracion(progreso.segundos_restantes)}
            </dd>
          </div>
        )}
      </dl>
    </div>
  );
}
