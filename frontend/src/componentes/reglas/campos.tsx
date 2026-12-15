import type { ReactNode } from "react";

/** Las clases de los campos del editor, las mismas que usan los demás pasos. */
export const CLASE_CAMPO =
  "w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm disabled:text-tenue";

interface PropsCampo {
  etiqueta: string;
  children: ReactNode;
  className?: string;
}

/** Un campo con su etiqueta visible: el `label` envuelve al control, así que
 *  el lector de pantalla lo nombra sin necesidad de `id`. */
export function Campo({ etiqueta, children, className = "" }: PropsCampo) {
  return (
    <label className={`block text-[0.8125rem] ${className}`}>
      <span className="font-medium text-tenue">{etiqueta}</span>
      <span className="mt-1 block">{children}</span>
    </label>
  );
}
