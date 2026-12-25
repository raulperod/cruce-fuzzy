import { Play, RotateCw } from "lucide-react";
import { useEffect, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import OpcionesSimilitud, { ALGORITMOS } from "../componentes/OpcionesSimilitud";
import { AccionPrincipal } from "../componentes/Pantalla";
import Tarjeta from "../componentes/Tarjeta";
import TarjetaOpcion from "../componentes/TarjetaOpcion";
import { useSondeo } from "../componentes/useSondeo";
import { type Accion, type EstadoAsistente, enMarcha } from "../estado/asistente";
import { limpiezaSinBlancos } from "../servicios/abreviaturas";
import { ErrorApi, api } from "../servicios/api";
import { columnasDeCadaDato, datosParaEnviar } from "../servicios/datosCruce";
import { duracion } from "../servicios/formato";

interface Props {
  estado: EstadoAsistente;
  despachar: (accion: Accion) => void;
  /** Pregunta antes si se van a perder decisiones tomadas a mano. */
  descartando: (hacer: () => void) => void;
}

export default function Paso3Similitud({ estado, despachar, descartando }: Props) {
  const [lanzando, setLanzando] = useState(false);
  const [cancelando, setCancelando] = useState(false);

  // Sondeo del progreso mientras el cruce está en marcha.
  const corriendo = enMarcha(estado);
  const sondeo = useSondeo({
    sesion: estado.sesion,
    idTarea: estado.idTarea,
    activo: corriendo,
    consultar: api.progreso,
    recoger: api.resumen,
    alProgresar: (progreso) => despachar({ tipo: "progreso", valor: progreso }),
    alCompletar: (resumen) => despachar({ tipo: "resumen", valor: resumen }),
    alCancelar: () => despachar({ tipo: "cruceCancelado" }),
    alFallar: (progreso) =>
      despachar({ tipo: "error", valor: progreso.mensaje_error ?? "El cruce terminó con un error." }),
    alPerder: (mensaje) => despachar({ tipo: "crucePerdido", mensaje }),
    sinContacto: "Se perdió el contacto con el cruce.",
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
      const respuesta = await api.lanzarCruce(estado.sesion!, {
        columna_a: estado.columnas.a!,
        columna_b: estado.columnas.b!,
        ...datosParaEnviar(estado),
        columna_exacta_a: estado.columnasExactas.a,
        columna_exacta_b: estado.columnasExactas.b,
        umbral: estado.umbral,
        algoritmo: estado.algoritmo,
        normalizacion: limpiezaSinBlancos(estado.normalizacion),
        permitir_multiples: estado.permitirMultiples,
      });
      despachar({
        tipo: "cruceLanzado",
        idTarea: respuesta.id_tarea,
        aviso: respuesta.aviso,
      });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo lanzar el cruce.",
      });
    } finally {
      setLanzando(false);
    }
  }


  async function cancelar() {
    setCancelando(true);
    try {
      await api.cancelarCruce(estado.sesion!, estado.idTarea!);
      // El sondeo verá la tarea cancelada y devolverá los ajustes.
    } catch (error) {
      setCancelando(false);
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cancelar el cruce.",
      });
    }
  }

  if (corriendo) {
    return (
      <div className="flex flex-col gap-4">
        {estado.avisoCruce && <Alerta tono="aviso">{estado.avisoCruce}</Alerta>}
        {sondeo.aviso && (
          <AvisoSinRespuesta aviso={sondeo.aviso} onDejarDeEsperar={sondeo.dejarDeEsperar} />
        )}
        <BarraProgreso progreso={estado.progreso} />
        <p className="pie text-center">
          Puede dejar esta pantalla abierta; el cruce se está ejecutando en el servidor.
        </p>
        <AccionPrincipal>
          <Boton tono="secundario" onClick={cancelar} cargando={cancelando}>
            Cancelar el cruce
          </Boton>
        </AccionPrincipal>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <OpcionesSimilitud
        umbral={estado.umbral}
        algoritmo={estado.algoritmo}
        normalizacion={estado.normalizacion}
        onUmbral={(valor) => despachar({ tipo: "umbral", valor })}
        onAlgoritmo={(valor) => despachar({ tipo: "algoritmo", valor })}
        onNormalizacion={(clave, valor) => despachar({ tipo: "normalizacion", clave, valor })}
        onEquivalencias={(valor) => despachar({ tipo: "equivalencias", valor })}
        descripcionUmbral="Por debajo de este valor, la fila queda «sin cruce»."
        ayudaUmbral="85 es un buen punto de partida: tolera errores de captura sin emparejar personas distintas. Baje a 75–80 si sus datos tienen abreviaturas que no estén en la lista."
        descripcionLimpieza="Se aplica a los dos archivos antes de comparar."
        resumenExtra={estado.permitirMultiples ? "se permite repetir" : "uno a uno"}
        extraCambiado={!estado.permitirMultiples}
        extra={
          <Tarjeta
            titulo="Repetición de coincidencias"
            descripcion="Qué hacer si varias filas de A apuntan a la misma fila de B."
          >
            <div role="radiogroup" aria-label="Repetición de coincidencias" className="flex flex-col gap-2.5">
              <TarjetaOpcion
                grupo="repeticion"
                elegida={estado.permitirMultiples}
                onElegir={() => despachar({ tipo: "permitirMultiples", valor: true })}
                titulo="Permitir repetición"
              >
                Una fila del Archivo B puede cruzarse con varias del A.
              </TarjetaOpcion>
              <TarjetaOpcion
                grupo="repeticion"
                elegida={!estado.permitirMultiples}
                onElegir={() => despachar({ tipo: "permitirMultiples", valor: false })}
                titulo="Asignación uno a uno"
              >
                Cada fila de B se usa una sola vez: se la queda la fila de A que más se le parece;
                las demás quedan «sin cruce».
              </TarjetaOpcion>
            </div>
          </Tarjeta>
        }
      />

      {estado.progreso?.estado === "error" && (
        <Alerta tono="error" titulo="El cruce no se completó">
          {estado.progreso.mensaje_error}
        </Alerta>
      )}

      {estado.resumen && (
        <Alerta tono="exito" titulo="Ya hay un resultado">
          El último cruce tardó {duracion(estado.resumen.segundos_total)}. Si cambió algún
          ajuste, vuelva a ejecutarlo; si no, pase directamente al resultado.
        </Alerta>
      )}

      <p className="pie text-center text-balance">
        Se compararán{" "}
        {columnasDeCadaDato(estado).map((dato, indice, todos) => (
          <span key={indice}>
            {indice > 0 && (indice === todos.length - 1 ? " y " : ", ")}
            <strong className="font-semibold text-tinta">{dato.a.join(" + ")}</strong> con{" "}
            <strong className="font-semibold text-tinta">{dato.b.join(" + ")}</strong>
          </span>
        ))}
        , con un umbral de <strong className="font-semibold text-tinta">{estado.umbral}</strong> y{" "}
        {(ALGORITMOS[estado.algoritmo]?.titulo ?? estado.algoritmo).toLowerCase()}.
        {estado.columnasExactas.a && estado.columnasExactas.b && (
          <>
            {" "}
            Sólo cruzarán las filas con el mismo valor en{" "}
            <strong className="font-semibold text-tinta">{estado.columnasExactas.a}</strong> y{" "}
            <strong className="font-semibold text-tinta">{estado.columnasExactas.b}</strong>.
          </>
        )}
      </p>

      <AccionPrincipal>
        <Boton
          tono={estado.resumen ? "secundario" : "primario"}
          onClick={() => descartando(() => void lanzar())}
          cargando={lanzando}
          icono={estado.resumen ? <RotateCw size={15} /> : <Play size={15} />}
        >
          {estado.resumen ? "Volver a ejecutar" : "Ejecutar el cruce"}
        </Boton>
      </AccionPrincipal>
    </div>
  );
}
