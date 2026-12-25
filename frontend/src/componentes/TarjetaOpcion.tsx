import { CheckCircle2 } from "lucide-react";
import type { ReactNode } from "react";

/** Una opción grande de un grupo de radio: se elige tocando toda la tarjeta y la elegida
 *  se ve por el borde, el fondo y la marca, no sólo por el color. */
export default function TarjetaOpcion({
  grupo,
  elegida,
  onElegir,
  titulo,
  children,
  disabled,
}: {
  /** El `name` común de las opciones del grupo. */
  grupo: string;
  elegida: boolean;
  onElegir: () => void;
  titulo: ReactNode;
  children?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label
      className={`pulsable pulsable-suave relative flex cursor-pointer flex-col rounded-panel p-3.5 pr-10 has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-50 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-acento ${
        elegida ? "bg-acento-suave inset-ring-2 inset-ring-acento" : "bg-relleno/50 hover:bg-relleno"
      }`}
    >
      <input
        type="radio"
        name={grupo}
        checked={elegida}
        disabled={disabled}
        onChange={onElegir}
        className="sr-only"
      />
      <span className="text-sm font-semibold [overflow-wrap:anywhere]">{titulo}</span>
      {children && <span className="pie mt-0.5 block [overflow-wrap:anywhere]">{children}</span>}
      {elegida && (
        <CheckCircle2 size={18} aria-hidden className="absolute top-3 right-3 text-acento" />
      )}
    </label>
  );
}
