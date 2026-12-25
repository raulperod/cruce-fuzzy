import type { ReactNode } from "react";

/** Toda caja de texto, lista desplegable y área de texto. En el celular, 44 px de alto y
 *  letra de 16 px: con menos, iOS amplía la página al tocarla. */
export const CLASE_CAMPO =
  "min-h-11 rounded-control border border-borde-fuerte bg-elevada px-3 py-2 text-base text-tinta disabled:cursor-not-allowed disabled:text-tenue sm:min-h-9 sm:text-sm";

/** El mismo, dentro de una fila: la hoja de un archivo, un filtro, una tabla. */
export const CLASE_CAMPO_COMPACTO =
  "min-h-11 rounded-control border border-borde-fuerte bg-elevada px-3 py-1 text-base text-tinta disabled:cursor-not-allowed disabled:text-tenue sm:min-h-8 sm:text-sm";

export const CLASE_ETIQUETA = "text-nota font-medium text-tenue";

interface Props {
  etiqueta: ReactNode;
  children: ReactNode;
  /** El `id` del control. Sin él, la etiqueta lo envuelve y lo nombra igual. */
  id?: string;
  /** Explicación debajo; con `id`, el control la liga con `aria-describedby="{id}-ayuda"`. */
  ayuda?: ReactNode;
  className?: string;
}

/** Un control con su etiqueta visible encima. */
export default function Campo({ etiqueta, children, id, ayuda, className = "" }: Props) {
  const Etiqueta = id ? "div" : "label";
  return (
    <Etiqueta className={`block ${className}`}>
      {id ? (
        <label htmlFor={id} className={`block ${CLASE_ETIQUETA}`}>
          {etiqueta}
        </label>
      ) : (
        <span className={`block ${CLASE_ETIQUETA}`}>{etiqueta}</span>
      )}
      <span className="mt-1.5 block">{children}</span>
      {ayuda && (
        <span id={id && `${id}-ayuda`} className="pie mt-1.5 block">
          {ayuda}
        </span>
      )}
    </Etiqueta>
  );
}
