import AvisoSinRespuesta from "./AvisoSinRespuesta";
import BarraProgreso from "./BarraProgreso";
import type { Generacion } from "./useGeneracion";

/** La barra de una descarga que se está preparando (`useGeneracion`) y, si el
 *  sondeo falla tres veces seguidas, el aviso con «Dejar de esperar». No hay
 *  «Cancelar»: el servidor no tiene forma de cancelar una generación. */
export default function EsperaGeneracion({
  generacion,
}: {
  generacion: Pick<Generacion<string>, "enMarcha" | "progreso" | "aviso" | "dejarDeEsperar">;
}) {
  return (
    <>
      {generacion.aviso && (
        <div className="mt-3">
          <AvisoSinRespuesta
            aviso={generacion.aviso}
            onDejarDeEsperar={generacion.dejarDeEsperar}
          />
        </div>
      )}
      {generacion.enMarcha && (
        <div className="mt-3">
          <BarraProgreso progreso={generacion.progreso} />
        </div>
      )}
    </>
  );
}
