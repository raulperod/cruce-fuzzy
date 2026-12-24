import { useState } from "react";

import Alerta from "../componentes/Alerta";
import ZonaCarga from "../componentes/ZonaCarga";
import type { Accion, EstadoRevisar } from "../estado/revisar";
import { ResumenArchivo } from "../pasos/Paso1Carga";
import { ErrorApi, api, comprobarTamano } from "../servicios/api";
import type { CambioHoja } from "../tipos/api";

interface Props {
  estado: EstadoRevisar;
  despachar: (accion: Accion) => void;
  asegurarSesion: () => Promise<string>;
}

/** Un solo archivo, en la ranura «a» de la sesión de esta tarea. */
export default function PasoArchivoRevisar({ estado, despachar, asegurarSesion }: Props) {
  const [cargando, setCargando] = useState(false);

  async function subir(archivo: File) {
    setCargando(true);
    despachar({ tipo: "error", valor: null });
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(archivo);
      const sesion = await asegurarSesion();
      despachar({ tipo: "archivo", valor: await api.subirArchivo(sesion, "a", archivo, "revisar") });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cargar el archivo.",
      });
    } finally {
      setCargando(false);
    }
  }

  async function cambiarHoja(cambio: CambioHoja) {
    setCargando(true);
    try {
      despachar({ tipo: "archivo", valor: await api.cambiarHoja(estado.sesion!, "a", cambio) });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo volver a leer el archivo.",
      });
    } finally {
      setCargando(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {estado.archivo ? (
        <ResumenArchivo
          info={estado.archivo}
          cargando={cargando}
          pedirFilas={() => api.primerasFilas(estado.sesion!, "a")}
          onCambiarHoja={cambiarHoja}
          onQuitar={() => despachar({ tipo: "archivo", valor: null })}
        />
      ) : (
        <ZonaCarga etiqueta="Archivo" cargando={cargando} onArchivo={subir} />
      )}
      {estado.propuestas && !estado.propuestas.copia && (
        <Alerta tono="aviso" titulo="De este archivo se descarga la lista, no una copia en color">
          {estado.propuestas.motivo_sin_copia}
        </Alerta>
      )}
    </div>
  );
}
