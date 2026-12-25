import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { ReactNode } from "react";

type Tono = "error" | "aviso" | "exito" | "info";

// Fondo teñido con el color del estado y el texto en la tinta normal: el
// color lo lleva el icono y el fondo, así el mensaje se lee sin esfuerzo.
const ESTILOS: Record<Tono, { caja: string; icono: ReactNode }> = {
  error: {
    caja: "bg-fallo-suave",
    icono: <XCircle size={18} className="shrink-0 text-fallo" />,
  },
  aviso: {
    caja: "bg-alerta-suave",
    icono: <AlertTriangle size={18} className="shrink-0 text-alerta" />,
  },
  exito: {
    caja: "bg-exito-suave",
    icono: <CheckCircle2 size={18} className="shrink-0 text-exito" />,
  },
  info: {
    caja: "bg-acento-suave",
    icono: <Info size={18} className="shrink-0 text-acento" />,
  },
};

interface Props {
  tono?: Tono;
  titulo?: string;
  children: ReactNode;
  /** Si el lector de pantalla debe leerla al aparecer. Por defecto, los
   *  errores y los avisos sí; la información que ya está en la página, no:
   *  anunciarla toda sólo hace ruido. */
  anunciar?: boolean;
}

export default function Alerta({
  tono = "info",
  titulo,
  children,
  anunciar = tono === "error" || tono === "aviso",
}: Props) {
  const estilo = ESTILOS[tono];
  return (
    <div
      role={!anunciar ? undefined : tono === "error" ? "alert" : "status"}
      className={`flex items-start gap-3 rounded-panel px-4 py-3 text-sm leading-relaxed text-tinta ${estilo.caja}`}
    >
      <span className="mt-0.5">{estilo.icono}</span>
      <div className="min-w-0 flex-1">
        {titulo && <p className="font-semibold">{titulo}</p>}
        <div className="[overflow-wrap:anywhere]">{children}</div>
      </div>
    </div>
  );
}
