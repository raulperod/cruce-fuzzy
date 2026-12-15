import type { ReactNode } from "react";

interface Props {
  etiqueta: string;
  ayuda?: ReactNode;
  activo: boolean;
  onCambio: (activo: boolean) => void;
  disabled?: boolean;
}

/** Fila de Ajustes: el texto a la izquierda y el interruptor a la derecha.
 *  Para opciones de sí/no; elegir elementos de una lista sigue siendo cosa
 *  de casillas. Toda la fila es pulsable, no sólo el interruptor. */
export default function Interruptor({ etiqueta, ayuda, activo, onCambio, disabled }: Props) {
  return (
    <label
      className={`flex items-center justify-between gap-4 py-3 ${
        disabled ? "cursor-not-allowed" : "cursor-pointer"
      }`}
    >
      <span className="min-w-0">
        <span className="block text-sm text-tinta">{etiqueta}</span>
        {ayuda && <span className="pie mt-0.5 block">{ayuda}</span>}
      </span>
      <input
        type="checkbox"
        role="switch"
        className="interruptor"
        checked={activo}
        disabled={disabled}
        onChange={(evento) => onCambio(evento.target.checked)}
      />
    </label>
  );
}
