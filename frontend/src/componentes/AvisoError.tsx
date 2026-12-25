import { useEffect, useRef } from "react";

import Alerta from "./Alerta";

/** El error de un paso. Las acciones que fallan suelen estar abajo (en la
 *  barra o al final de la página) y el aviso sale arriba: sin llevarlo a la
 *  vista, quien dio clic no se entera de que algo salió mal. */
export default function AvisoError({
  mensaje,
  titulo = "No se pudo continuar",
}: {
  mensaje: string;
  titulo?: string;
}) {
  const contenedor = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const quieto = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    contenedor.current?.scrollIntoView({
      block: "nearest",
      behavior: quieto ? "auto" : "smooth",
    });
  }, [mensaje]);

  return (
    <div ref={contenedor} className="desplegar mb-5 scroll-mt-20">
      <Alerta tono="error" titulo={titulo}>
        {mensaje}
      </Alerta>
    </div>
  );
}
