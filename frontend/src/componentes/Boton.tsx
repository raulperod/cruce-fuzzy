import { Loader2 } from "lucide-react";
import { type ButtonHTMLAttributes, type ReactNode, type Ref, forwardRef } from "react";

type Tono = "primario" | "secundario" | "sutil" | "peligro" | "peligro-lleno";

// Primario: relleno azul, la acción principal de la pantalla (una sola).
// Secundario: relleno gris translúcido, como los botones "bordered" de Apple.
// Sutil: sólo texto en azul, para acciones de poco peso.
// Peligro: texto rojo sobre relleno gris; el rojo avisa sin gritar.
// Peligro lleno: sólo como confirmación dentro de una alerta, cuando ya se ha
// leído qué se va a perder.
const TONOS: Record<Tono, string> = {
  primario:
    "bg-acento-solido text-sobre-acento hover:bg-acento-solido-activo disabled:bg-relleno disabled:text-tenue",
  secundario: "bg-relleno text-acento hover:bg-borde disabled:text-tenue",
  sutil: "bg-transparent text-acento hover:bg-relleno disabled:text-tenue",
  peligro: "bg-relleno text-fallo hover:bg-fallo-suave disabled:text-tenue",
  "peligro-lleno": "bg-fallo-solido text-sobre-acento hover:brightness-95 disabled:opacity-60",
};

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  tono?: Tono;
  cargando?: boolean;
  icono?: ReactNode;
}

/** Con `ref`, para poder devolverle el foco cuando desaparece lo que lo tenía. */
export default forwardRef(function Boton(
  {
    tono = "primario",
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
      {...resto}
      ref={ref}
      disabled={disabled || cargando}
      className={`pulsable inline-flex min-h-11 items-center sm:min-h-9 justify-center gap-1.5 rounded-(--radius-control) px-4 py-2 text-sm font-medium disabled:cursor-not-allowed ${TONOS[tono]} ${className}`}
    >
      {cargando ? <Loader2 size={15} className="animate-spin" /> : icono}
      {children}
    </button>
  );
});
