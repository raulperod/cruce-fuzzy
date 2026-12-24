import { Play, RotateCw } from "lucide-react";
import { useEffect, useState } from "react";

import Alerta from "../componentes/Alerta";
import { limpiezaSinBlancos } from "../componentes/Abreviaturas";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import OpcionesSimilitud, { ALGORITMOS } from "../componentes/OpcionesSimilitud";
import { AccionPrincipal } from "../componentes/Pantalla";
import { useSondeo } from "../componentes/useSondeo";
import { type Accion, type EstadoDuplicados, enMarcha } from "../estado/duplicados";
import { ErrorApi, apiDuplicados } from "../servicios/api";

interface Props {
  estado: EstadoDuplicados;
  despachar: (accion: Accion) => void;
  /** Pregunta antes si se van a perder decisiones tomadas a mano. */
  descartando: (hacer: () => void) => void;
}

export default function PasoSimilitud({ estado, despachar, descartando }: Props) {
  const [lanzando, setLanzando] = useState(false);
  const [cancelando, setCancelando] = useState(false);

  // Sondeo del progreso mientras la búsqueda está en marcha.
  const corriendo = enMarcha(estado);
  const sondeo = useSondeo({
    sesion: estado.sesion,
    idTarea: estado.idTarea,
    activo: corriendo,
    consultar: apiDuplicados.progreso,
    recoger: apiDuplicados.resumen,
    alProgresar: (progreso) => despachar({ tipo: "progreso", valor: progreso }),
    alCompletar: (resumen) => despachar({ tipo: "resumen", valor: resumen }),
    alCancelar: () => despachar({ tipo: "cancelado" }),
    alFallar: (progreso) =>
      despachar({
        tipo: "error",
        valor: progreso.mensaje_error ?? "La búsqueda terminó con un error.",
      }),
    alPerder: (mensaje) => despachar({ tipo: "tareaPerdida", mensaje }),
    sinContacto: "Se perdió el contacto con la búsqueda.",
  });

  // Cualquier cambio de tarea (otra lanzada, cancelada, soltada) deja «Cancelar»
  // disponible: si la anterior terminó justo al darle clic, no se arrastra.
  useEffect(() => {
    setCancelando(false);
  }, [estado.idTarea]);

  async function lanzar() {
    setLanzando(true);
    despachar({ tipo: "error", valor: null });
    try {
      const respuesta = await apiDuplicados.lanzar(estado.sesion!, {
        columna: estado.columna!,
        columna_exacta: estado.columnaExacta,
        umbral: estado.umbral,
        algoritmo: estado.algoritmo,
        normalizacion: limpiezaSinBlancos(estado.normalizacion),
      });
      despachar({ tipo: "lanzado", idTarea: respuesta.id_tarea, aviso: respuesta.aviso });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo lanzar la búsqueda.",
      });
    } finally {
      setLanzando(false);
    }
  }

  async function cancelar() {
    setCancelando(true);
    try {
      await apiDuplicados.cancelar(estado.sesion!, estado.idTarea!);
      // El sondeo verá la tarea cancelada y devolverá los ajustes.
    } catch (error) {
      setCancelando(false);
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cancelar la búsqueda.",
      });
    }
  }

  if (corriendo) {
    return (
      <div className="flex flex-col gap-4">
        {estado.aviso && <Alerta tono="aviso">{estado.aviso}</Alerta>}
        {sondeo.aviso && (
          <AvisoSinRespuesta aviso={sondeo.aviso} onDejarDeEsperar={sondeo.dejarDeEsperar} />
        )}
        <BarraProgreso progreso={estado.progreso} />
        <p className="pie text-center">
          Puede dejar esta pantalla abierta; la búsqueda se está ejecutando en el servidor.
        </p>
        <AccionPrincipal>
          <Boton tono="secundario" onClick={cancelar} cargando={cancelando}>
            Cancelar la búsqueda
          </Boton>
        </AccionPrincipal>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <OpcionesSimilitud
        umbral={estado.umbral}
        // El mismo que `umbral_minimo_duplicados` del servidor, que es quien decide.
        minimo={50}
        algoritmo={estado.algoritmo}
        normalizacion={estado.normalizacion}
        onUmbral={(valor) => despachar({ tipo: "umbral", valor })}
        onAlgoritmo={(valor) => despachar({ tipo: "algoritmo", valor })}
        onNormalizacion={(clave, valor) => despachar({ tipo: "normalizacion", clave, valor })}
        onEquivalencias={(valor) => despachar({ tipo: "equivalencias", valor })}
        descripcionUmbral="Dos filas se consideran posibles duplicados si se parecen al menos esto."
        ayudaUmbral="Más alto: sólo los casi idénticos. Más bajo: encuentra más, pero con más falsos duplicados. 90 es un buen punto de partida; no baja de 50, porque por debajo casi todo se parece a todo."
        descripcionLimpieza="Se aplica a la columna antes de comparar."
      />

      {estado.progreso?.estado === "error" && (
        <Alerta tono="error" titulo="La búsqueda no se completó">
          {estado.progreso.mensaje_error}
        </Alerta>
      )}

      <p className="pie text-center text-balance">
        Se buscarán filas parecidas en{" "}
        <strong className="font-semibold text-tinta">{estado.columna}</strong>
        {estado.columnaExacta && (
          <>
            {" "}
            con la misma{" "}
            <strong className="font-semibold text-tinta">{estado.columnaExacta}</strong>
          </>
        )}
        , con un umbral de <strong className="font-semibold text-tinta">{estado.umbral}</strong>{" "}
        y {(ALGORITMOS[estado.algoritmo]?.titulo ?? estado.algoritmo).toLowerCase()}.
      </p>

      <AccionPrincipal>
        <Boton
          onClick={() => descartando(() => void lanzar())}
          cargando={lanzando}
          icono={estado.progreso?.estado === "error" ? <RotateCw size={15} /> : <Play size={15} />}
        >
          Buscar duplicados
        </Boton>
      </AccionPrincipal>
    </div>
  );
}
