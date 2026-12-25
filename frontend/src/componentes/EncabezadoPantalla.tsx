import { ArrowLeft } from "lucide-react";
import type { ReactNode, Ref } from "react";

import Boton from "./Boton";

/** El título de una pantalla que no es un paso (Usuarios, Actividad, Estado…), con su
 *  «Volver» y, si las tiene, sus acciones. Quien la usa le da el foco al título con `referencia`. */
export default function EncabezadoPantalla({
  titulo,
  descripcion,
  onVolver,
  acciones,
  referencia,
}: {
  titulo: string;
  descripcion?: ReactNode;
  onVolver?: () => void;
  /** Botones de toda la pantalla, como «Actualizar». */
  acciones?: ReactNode;
  referencia?: Ref<HTMLHeadingElement>;
}) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h2 ref={referencia} tabIndex={-1} className="titulo-grande outline-none">
          {titulo}
        </h2>
        {descripcion && (
          <p className="mt-1.5 max-w-2xl text-cuerpo leading-relaxed text-tenue">{descripcion}</p>
        )}
      </div>
      {(onVolver || acciones) && (
        <div className="flex flex-wrap gap-2">
          {onVolver && (
            <Boton tono="secundario" onClick={onVolver} icono={<ArrowLeft size={15} />}>
              Volver
            </Boton>
          )}
          {acciones}
        </div>
      )}
    </header>
  );
}
