import { Trash2 } from "lucide-react";
import { useState } from "react";

import Dialogo from "../componentes/Dialogo";
import ZonaCarga from "../componentes/ZonaCarga";
import type { Accion, EstadoComparar } from "../estado/comparar";
import { ResumenArchivo } from "../pasos/Paso1Carga";
import { ErrorApi, api, comprobarTamano } from "../servicios/api";
import type { CambioHoja, Ranura } from "../tipos/api";

interface Props {
  estado: EstadoComparar;
  despachar: (accion: Accion) => void;
  asegurarSesion: () => Promise<string>;
}

const ETIQUETAS: Record<Ranura, string> = { a: "Versión original", b: "Versión nueva" };
const AYUDAS: Record<Ranura, string> = {
  a: "La que usted repartió o la del mes anterior.",
  b: "La que le devolvieron o la de este mes.",
};

export default function PasoArchivos({ estado, despachar, asegurarSesion }: Props) {
  const [cargando, setCargando] = useState<Ranura | null>(null);
  const [aCambiar, setACambiar] = useState<Ranura | null>(null);

  async function subir(ranura: Ranura, archivo: File) {
    setCargando(ranura);
    despachar({ tipo: "error", valor: null });
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(archivo);
      const sesion = await asegurarSesion();
      despachar({ tipo: "archivo", ranura, valor: await api.subirArchivo(sesion, ranura, archivo, "comparar") });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cargar el archivo.",
      });
    } finally {
      setCargando(null);
    }
  }

  async function cambiarHoja(ranura: Ranura, cambio: CambioHoja) {
    setCargando(ranura);
    try {
      despachar({
        tipo: "archivo",
        ranura,
        valor: await api.cambiarHoja(estado.sesion!, ranura, cambio),
      });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo volver a leer el archivo.",
      });
    } finally {
      setCargando(null);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <Dialogo
        abierto={aCambiar !== null}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo={`¿Cambiar la ${aCambiar ? ETIQUETAS[aCambiar].toLowerCase() : "versión"}?`}
        textoConfirmar="Cambiar"
        onCancelar={() => setACambiar(null)}
        onConfirmar={() => {
          if (aCambiar) despachar({ tipo: "archivo", ranura: aCambiar, valor: null });
          setACambiar(null);
        }}
      >
        Se descartará la comparación que ya tiene. Si necesita el informe, descárguelo antes.
      </Dialogo>
      {(["a", "b"] as Ranura[]).map((ranura) => {
        const info = estado.archivos[ranura];
        return (
          <div key={ranura} className="flex flex-col gap-3">
            <div>
              <h3 className="titular">{ETIQUETAS[ranura]}</h3>
              <p className="pie mt-0.5">{AYUDAS[ranura]}</p>
            </div>
            {info ? (
              <ResumenArchivo
                info={info}
                cargando={cargando === ranura}
                pedirFilas={() => api.primerasFilas(estado.sesion!, ranura)}
                onCambiarHoja={(cambio) => cambiarHoja(ranura, cambio)}
                onQuitar={() =>
                  // Cambiar una versión tira la comparación: si la hay, se pregunta.
                  estado.resumen
                    ? setACambiar(ranura)
                    : despachar({ tipo: "archivo", ranura, valor: null })
                }
              />
            ) : (
              <ZonaCarga
                etiqueta={ETIQUETAS[ranura]}
                cargando={cargando === ranura}
                onArchivo={(archivo) => subir(ranura, archivo)}
              />
            )}
          </div>
        );
      })}
    </div>
  );
}
