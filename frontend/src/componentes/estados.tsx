import { Loader2 } from "lucide-react";
import type { ReactNode } from "react";

/** Mientras llega algo, donde va a aparecer. Dice qué se espera, y sólo si se tarda. */
export function Cargando({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <p role="status" className={`tarde flex items-center gap-2 text-sm text-tenue ${className}`}>
      <Loader2 size={15} aria-hidden className="shrink-0 animate-spin" />
      {children}
    </p>
  );
}

/** Un hueco sin nada: por qué está vacío y, si se puede, qué hacer. */
export function Vacio({ children, accion }: { children: ReactNode; accion?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-8 text-center text-sm text-tenue">
      <p className="max-w-md text-pretty">{children}</p>
      {accion}
    </div>
  );
}
