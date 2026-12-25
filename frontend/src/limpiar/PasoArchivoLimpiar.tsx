import { Trash2 } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import Dialogo from "../componentes/Dialogo";
import ZonaCarga from "../componentes/ZonaCarga";
import {
  AVISO_DESCARTAR,
  type Accion,
  type EstadoLimpiar,
  resultadoSinDescargar,
} from "../estado/limpiar";
import { ResumenArchivo } from "../pasos/Paso1Carga";
import { ErrorApi, api, comprobarTamano } from "../servicios/api";
import type { CambioHoja } from "../tipos/api";

interface Props {
  estado: EstadoLimpiar;
  despachar: (accion: Accion) => void;
  asegurarSesion: () => Promise<string>;
}

/** Algo que tiraría el archivo limpio sin descargar: se pregunta antes. */
type Pendiente = { tipo: "quitar" } | { tipo: "hoja"; cambio: CambioHoja };

/** Un solo archivo, en la ranura «a» de la sesión de esta tarea. */
export default function PasoArchivoLimpiar({ estado, despachar, asegurarSesion }: Props) {
  const [cargando, setCargando] = useState(false);
  const [pendiente, setPendiente] = useState<Pendiente | null>(null);

  async function subir(archivo: File) {
    setCargando(true);
    despachar({ tipo: "error", valor: null });
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(archivo);
      const sesion = await asegurarSesion();
      despachar({ tipo: "archivo", valor: await api.subirArchivo(sesion, "a", archivo, "limpiar") });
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

  function ejecutar(accion: Pendiente) {
    if (accion.tipo === "quitar") despachar({ tipo: "archivo", valor: null });
    else cambiarHoja(accion.cambio);
  }

  /** Con un archivo limpio sin descargar, cambiar de archivo u hoja lo tira:
   *  se pregunta. Ya descargado, no se pierde nada. */
  function pedir(accion: Pendiente) {
    if (resultadoSinDescargar(estado)) setPendiente(accion);
    else ejecutar(accion);
  }

  return (
    <div className="flex flex-col gap-3">
      <Dialogo
        abierto={pendiente !== null}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo={
          pendiente?.tipo !== "hoja"
            ? "¿Cambiar el archivo?"
            : "hoja" in pendiente.cambio
              ? "¿Cambiar de hoja?"
              : "¿Cambiar la fila de los nombres?"
        }
        textoConfirmar="Cambiar"
        onCancelar={() => setPendiente(null)}
        onConfirmar={() => {
          if (pendiente) ejecutar(pendiente);
          setPendiente(null);
        }}
      >
        {AVISO_DESCARTAR}
      </Dialogo>
      {estado.archivo ? (
        <ResumenArchivo
          info={estado.archivo}
          cargando={cargando}
          pedirFilas={() => api.primerasFilas(estado.sesion!, "a")}
          onCambiarHoja={(cambio) => pedir({ tipo: "hoja", cambio })}
          onQuitar={() => pedir({ tipo: "quitar" })}
        />
      ) : (
        <ZonaCarga objeto="el archivo" cargando={cargando} onArchivo={subir} />
      )}
      {estado.archivo && estado.saleSinFormato && (
        <Alerta tono="aviso">
          Los .xls no se pueden escribir en su formato: el archivo limpio saldrá como .xlsx,
          sin colores ni listas.
        </Alerta>
      )}
    </div>
  );
}
