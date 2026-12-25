import { Loader2 } from "lucide-react";
import { type ButtonHTMLAttributes, type ReactNode, type Ref, forwardRef } from "react";

export type TonoBoton =
  | "primario"
  | "secundario"
  | "sutil"
  | "peligro"
  | "peligro-sutil"
  | "peligro-lleno";

// Primario: relleno del color de la tarea, la acción principal de la pantalla (una sola).
// Secundario: relleno gris translúcido, como los botones "bordered" de Apple.
// Sutil: sólo texto, para acciones de poco peso.
// Peligro (y su versión sutil): texto rojo; avisa sin gritar.
// Peligro lleno: sólo como confirmación dentro de una alerta, cuando ya se ha
// leído qué se va a perder.
// El texto va en el tono oscuro del acento: el normal no llega a 4,5:1 sobre el relleno.
const TONOS: Record<TonoBoton, string> = {
  primario:
    "bg-acento-solido text-sobre-acento hover:bg-acento-solido-activo disabled:bg-relleno disabled:text-tenue",
  secundario: "bg-relleno text-acento-oscuro hover:bg-borde disabled:text-tenue",
  sutil: "bg-transparent text-acento-oscuro hover:bg-relleno disabled:text-tenue",
  peligro: "bg-relleno text-fallo-oscuro hover:bg-fallo-suave disabled:text-tenue",
  "peligro-sutil": "bg-transparent text-fallo-oscuro hover:bg-fallo-suave disabled:text-tenue",
  "peligro-lleno": "bg-fallo-solido text-sobre-acento hover:brightness-95 disabled:opacity-60",
};

// Compacto: dentro de una fila, una tabla o junto a un texto. En el celular los dos
// miden 44 px de alto, que es lo que pide el dedo.
const TAMANOS = {
  normal: "min-h-11 gap-1.5 px-4 py-2 text-sm sm:min-h-9",
  compacto: "min-h-11 gap-1 px-2 py-1 text-nota sm:min-h-7",
};

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  tono?: TonoBoton;
  tamano?: keyof typeof TAMANOS;
  cargando?: boolean;
  icono?: ReactNode;
}

/** Con `ref`, para poder devolverle el foco cuando desaparece lo que lo tenía. */
export default forwardRef(function Boton(
  {
    tono = "primario",
    tamano = "normal",
    cargando = false,
    icono,
    children,
    className = "",
    disabled,
    ...resto
  }: Props,
  ref: Ref<HTMLButtonElement>,
) {
  return (
    <button
      type="button"
      {...resto}
      ref={ref}
      disabled={disabled || cargando}
      aria-busy={cargando || undefined}
      className={`pulsable inline-flex items-center justify-center rounded-control font-medium disabled:cursor-not-allowed ${TAMANOS[tamano]} ${TONOS[tono]} ${className}`}
    >
      {cargando ? <Loader2 size={15} aria-hidden className="shrink-0 animate-spin" /> : icono}
      {children}
    </button>
  );
});
