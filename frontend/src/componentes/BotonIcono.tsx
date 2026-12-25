import { type ButtonHTMLAttributes, type ReactNode, type Ref, forwardRef } from "react";

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** Qué hace, para el lector de pantalla y al pasar el puntero. */
  etiqueta: string;
  icono: ReactNode;
  /** `cerrar` lleva relleno: es la salida de un panel y tiene que verse. */
  tono?: "neutro" | "peligro" | "cerrar";
}

const TONOS = {
  neutro: "text-tenue hover:bg-relleno hover:text-tinta",
  peligro: "text-tenue hover:bg-fallo-suave hover:text-fallo-oscuro",
  cerrar: "bg-relleno text-tenue hover:text-tinta",
};

/** Un botón de sólo símbolo: únicamente para lo que se entiende sin palabras (cerrar,
 *  quitar, subir, bajar). Con cualquier otra cosa, un `Boton` con su texto. */
export default forwardRef(function BotonIcono(
  { etiqueta, icono, tono = "neutro", className = "", ...resto }: Props,
  ref: Ref<HTMLButtonElement>,
) {
  return (
    <button
      type="button"
      title={etiqueta}
      {...resto}
      ref={ref}
      aria-label={etiqueta}
      className={`pulsable inline-flex size-11 shrink-0 items-center justify-center rounded-full disabled:cursor-not-allowed disabled:opacity-40 sm:size-8 ${TONOS[tono]} ${className}`}
    >
      {icono}
    </button>
  );
});
