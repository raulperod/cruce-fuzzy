import Alerta from "./Alerta";
import Boton from "./Boton";
import type { AvisoSondeo } from "./useSondeo";

/** El aviso de una tarea en segundo plano que no se puede seguir (tres fallas
 *  seguidas del sondeo), con la salida de dejar de esperarla. Mientras se
 *  muestra, la tarea sigue «en marcha»: no se puede lanzar otra encima.
 *
 *  «El servidor no responde» sólo cuando no se llegó a él; si respondió con
 *  un error, se dice lo que respondió, sin culpar a la conexión. Con el acceso
 *  por internet caducado, sólo el mensaje de recargar. */
export default function AvisoSinRespuesta({
  aviso,
  onDejarDeEsperar,
}: {
  aviso: AvisoSondeo;
  onDejarDeEsperar: () => void;
}) {
  if (aviso.recargar) {
    // Ya no se pregunta: hasta recargar, cada pregunta daría lo mismo. «Dejar
    // de esperar» no se ofrece: en los trabajos con estado guardado, soltaría una
    // tarea que tras recargar se sigue. Las descargas que se generan, Separar y
    // las dos copias no se recuperan al recargar: se vuelven a lanzar.
    return (
      <Alerta tono="aviso" titulo="Hay que recargar la página">
        <p>{aviso.mensaje}</p>
        <div className="mt-2.5">
          <Boton tono="secundario" onClick={() => window.location.reload()}>
            Recargar la página
          </Boton>
        </div>
      </Alerta>
    );
  }
  return (
    <Alerta
      tono="aviso"
      titulo={aviso.sinConexion ? "El servidor no responde" : "No se puede seguir la tarea"}
    >
      <p>
        {aviso.mensaje} Se sigue intentando: este aviso se quitará solo en cuanto{" "}
        {aviso.sinConexion ? "vuelva a responder." : "la tarea se pueda seguir de nuevo."}
      </p>
      <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-2">
        <Boton tono="secundario" onClick={onDejarDeEsperar}>
          Dejar de esperar
        </Boton>
        <span className="pie">
          La tarea puede seguir en el servidor; si vuelve a responder, lo mejor es lanzarla de
          nuevo.
        </span>
      </div>
    </Alerta>
  );
}
