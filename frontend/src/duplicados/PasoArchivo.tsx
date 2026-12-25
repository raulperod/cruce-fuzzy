import { Trash2 } from "lucide-react";
import { useState } from "react";

import Dialogo from "../componentes/Dialogo";
import ZonaCarga from "../componentes/ZonaCarga";
import type { Accion, EstadoDuplicados } from "../estado/duplicados";
import { ResumenArchivo } from "../pasos/Paso1Carga";
import { ErrorApi, api, comprobarTamano } from "../servicios/api";
import type { CambioHoja } from "../tipos/api";

interface Props {
  estado: EstadoDuplicados;
  despachar: (accion: Accion) => void;
  asegurarSesion: () => Promise<string>;
  /** Pregunta antes si se van a perder decisiones tomadas a mano. */
  descartando: (hacer: () => void) => void;
}

/** Un solo archivo, en la ranura «a» de la sesión de esta tarea. */
export default function PasoArchivo({ estado, despachar, asegurarSesion, descartando }: Props) {
  const [cargando, setCargando] = useState(false);
  const [aCambiar, setACambiar] = useState(false);

  async function subir(archivo: File) {
    setCargando(true);
    despachar({ tipo: "error", valor: null });
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(archivo);
      const sesion = await asegurarSesion();
      despachar({ tipo: "archivo", valor: await api.subirArchivo(sesion, "a", archivo, "duplicados") });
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
      <Dialogo
        abierto={aCambiar}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo="¿Cambiar el archivo?"
        textoConfirmar="Cambiar"
        onCancelar={() => setACambiar(false)}
        onConfirmar={() => {
          despachar({ tipo: "archivo", valor: null });
          setACambiar(false);
        }}
      >
        Se descartará el resultado que ya tiene. Si lo necesita, descárguelo antes.
      </Dialogo>
      {estado.archivo ? (
        <ResumenArchivo
          info={estado.archivo}
          cargando={cargando}
          pedirFilas={() => api.primerasFilas(estado.sesion!, "a")}
          onCambiarHoja={(cambio) => descartando(() => void cambiarHoja(cambio))}
          onQuitar={() =>
            // Cambiar el archivo tira el resultado: si lo hay, se pregunta.
            estado.resumen ? setACambiar(true) : despachar({ tipo: "archivo", valor: null })
          }
        />
      ) : (
        <ZonaCarga objeto="el archivo" cargando={cargando} onArchivo={subir} />
      )}
    </div>
  );
}
