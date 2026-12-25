import type { ReactNode } from "react";

interface Props {
  titulo?: string;
  descripcion?: string;
  accion?: ReactNode;
  children: ReactNode;
  className?: string;
}

/** Grupo al estilo de las listas agrupadas de Apple: superficie redondeada
 *  sobre el fondo gris, con el título dentro y la acción alineada a la
 *  derecha, junto a lo que controla. */
export default function Tarjeta({ titulo, descripcion, accion, children, className = "" }: Props) {
  return (
    <section className={`rounded-tarjeta bg-superficie ${className}`}>
      {(titulo || accion) && (
        <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 px-5 pt-4">
          <div className="min-w-0">
            {titulo && <h3 className="titular [overflow-wrap:anywhere]">{titulo}</h3>}
            {descripcion && <p className="pie mt-0.5">{descripcion}</p>}
          </div>
          {accion}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}
