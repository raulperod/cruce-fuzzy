import { ChevronDown } from "lucide-react";
import { type ReactNode, useId, useState } from "react";

interface Props {
  titulo: string;
  /** Qué hay dentro o qué se eligió, para no tener que abrirla. */
  resumen?: ReactNode;
  children: ReactNode;
  /** Lo de dentro son tarjetas: van debajo, no dentro de ésta (nunca una en otra). */
  suelto?: boolean;
  /** Sin ellos se abre y se cierra sola. */
  abierto?: boolean;
  onCambio?: (abierto: boolean) => void;
}

/** Una tarjeta que esconde lo que casi nadie toca. */
export default function Plegable({ titulo, resumen, children, suelto = false, abierto, onCambio }: Props) {
  const id = useId();
  const [propio, setPropio] = useState(false);
  const visible = abierto ?? propio;
  const contenido = visible && (
    <div id={id} className={`desplegar ${suelto ? "flex flex-col gap-5" : "px-5 pb-5"}`}>
      {children}
    </div>
  );
  const cabecera = (
    <div className="rounded-tarjeta bg-superficie">
      <button
        type="button"
        aria-expanded={visible}
        aria-controls={id}
        onClick={() => (onCambio ?? setPropio)(!visible)}
        className="pulsable pulsable-suave flex w-full items-center justify-between gap-4 rounded-tarjeta px-5 py-4 text-left"
      >
        <span className="min-w-0">
          <span className="titular block">{titulo}</span>
          {resumen && <span className="pie mt-0.5 block">{resumen}</span>}
        </span>
        <ChevronDown
          size={18}
          aria-hidden
          className={`shrink-0 text-tenue transition-transform duration-200 ease-salida ${visible ? "rotate-180" : ""}`}
        />
      </button>
      {!suelto && contenido}
    </div>
  );
  return suelto ? (
    <div className="flex flex-col gap-5">
      {cabecera}
      {contenido}
    </div>
  ) : (
    cabecera
  );
}
