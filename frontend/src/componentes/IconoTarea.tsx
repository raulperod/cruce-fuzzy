import {
  ClipboardCheck,
  Combine,
  CopyCheck,
  GitCompare,
  GitCompareArrows,
  Layers,
  ListChecks,
  type LucideIcon,
  Split,
  WandSparkles,
} from "lucide-react";

/** Cada trabajo con su color y su símbolo, los mismos en la cabecera y en la tarjeta de
 *  inicio: así se reconoce dónde se está. */
export const ASPECTO = {
  cruce: { color: "bg-acento-solido", icono: GitCompareArrows },
  consolidar: { color: "bg-indigo", icono: Layers },
  separar: { color: "bg-verde", icono: Split },
  duplicados: { color: "bg-verdeazulado", icono: CopyCheck },
  comparar: { color: "bg-violeta", icono: GitCompare },
  unir: { color: "bg-frambuesa", icono: Combine },
  limpiar: { color: "bg-ambar", icono: WandSparkles },
  revisar: { color: "bg-pizarra", icono: ClipboardCheck },
  reglas: { color: "bg-oliva", icono: ListChecks },
} satisfies Record<string, { color: string; icono: LucideIcon }>;

export type TareaConAspecto = keyof typeof ASPECTO;

/** El mosaico de una tarea: el símbolo en blanco sobre su color. El de Cruzar es también
 *  el de la aplicación. */
export default function IconoTarea({
  tarea,
  tamano = "normal",
}: {
  tarea: TareaConAspecto;
  tamano?: "normal" | "grande";
}) {
  const { color, icono: Icono } = ASPECTO[tarea];
  return (
    <span
      aria-hidden
      className={`flex shrink-0 items-center justify-center text-sobre-acento ${
        tamano === "grande" ? "size-10 rounded-[0.625rem]" : "size-8 rounded-[0.5625rem]"
      } ${color}`}
    >
      <Icono size={tamano === "grande" ? 20 : 17} />
    </span>
  );
}
