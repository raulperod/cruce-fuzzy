import { Download } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import { AccionPrincipal } from "../componentes/Pantalla";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import { useVistaPorPartes } from "../componentes/useVistaPorPartes";
import type { Accion, EstadoDuplicados } from "../estado/duplicados";
import { ErrorApi, apiDuplicados } from "../servicios/api";
import { hoy } from "../servicios/configuracion";
import { duracion, numero, plural } from "../servicios/formato";
import type { RespuestaVistaPrevia } from "../tipos/api";
import type { FilasSalida } from "../tipos/duplicados";

interface Props {
  estado: EstadoDuplicados;
  despachar: (accion: Accion) => void;
  /** Avisa de si se está preparando la descarga, para que el asistente
   *  bloquee la barra de pasos mientras tanto (salir la dejaría huérfana). */
  onEnMarcha?: (enMarcha: boolean) => void;
}


export default function PasoResultado({ estado, despachar, onEnMarcha }: Props) {
  const [formato, setFormato] = useState<"xlsx" | "csv">("xlsx");
  const [filas, setFilas] = useState<FilasSalida>("duplicados");
  const { sesion, idTarea, resumen, filtro } = estado;

  // El archivo se genera en segundo plano y se sigue su progreso.
  const generacion = useGeneracion<"descarga">({
    consultar: (sesionActual, generacionActual) =>
      apiDuplicados.progresoSalida(sesionActual, idTarea!, generacionActual),
    recoger: (sesionActual, generacionActual) =>
      apiDuplicados.resultadoSalida(sesionActual, idTarea!, generacionActual),
    alDescargar: () => despachar({ tipo: "descargado" }),
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el archivo.",
    sinContacto: "Se perdió el contacto con la preparación del archivo.",
  });
  const generando = generacion.enMarcha;
  useAvisarEnMarcha(generando, onEnMarcha);

  const vista = useVistaPorPartes<RespuestaVistaPrevia>(
    sesion && idTarea && resumen && resumen.grupos > 0 ? `${sesion}|${idTarea}|${filtro}` : null,
    (desplazamiento, limite) =>
      apiDuplicados.vistaPrevia(sesion!, idTarea!, { filtro, limite, desplazamiento }),
    (error) =>
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo preparar la vista previa.",
      }),
  );
  const previa = vista.datos;

  function descargar() {
    despachar({ tipo: "error", valor: null });
    void generacion.generar("descarga", sesion!, (actual) =>
      apiDuplicados.generarSalida(actual, idTarea!, { formato, filas }),
    );
  }

  if (!resumen) return null;

  const ajustarUmbral = (
    <button
      type="button"
      onClick={() => despachar({ tipo: "paso", valor: 3 })}
      disabled={generando}
      className="pulsable shrink-0 rounded-md px-2 py-1 font-medium text-acento hover:bg-relleno disabled:cursor-not-allowed disabled:text-tenue disabled:hover:bg-transparent"
    >
      Ajustar el umbral
    </button>
  );
  const encontrados = `Se encontraron ${plural(resumen.grupos, "grupo", "grupos")} con ${plural(resumen.filas_en_grupos, "fila", "filas")}`;

  return (
    <div className="flex flex-col gap-5">
      {/* El veredicto primero: lo que hay que hacer con el resultado. */}
      {resumen.grupos === 0 ? (
        <Alerta tono="info" titulo={`No se encontraron duplicados con un parecido de ${resumen.umbral} o más`}>
          <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
            <span className="max-w-2xl">
              Si esperaba encontrar alguno, pruebe con un umbral más bajo.
            </span>
            {ajustarUmbral}
          </span>
        </Alerta>
      ) : resumen.grupos_revisar > 0 ? (
        <Alerta
          tono="aviso"
          titulo={`${encontrados} · revise ${plural(resumen.grupos_revisar, "grupo", "grupos")}`}
        >
          <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
            <span className="max-w-2xl">
              {resumen.grupos_revisar === 1
                ? "En un grupo no todos se parecen entre sí, o tiene demasiadas filas: puede que junte a personas distintas."
                : "En esos grupos no todos se parecen entre sí, o tienen demasiadas filas: puede que junten a personas distintas."}
            </span>
            {filtro !== "revisar" && (
              <button
                type="button"
                onClick={() => despachar({ tipo: "filtro", valor: "revisar" })}
                className="pulsable shrink-0 rounded-md px-2 py-1 font-medium text-acento hover:bg-relleno"
              >
                Ver los grupos por revisar
              </button>
            )}
          </span>
        </Alerta>
      ) : (
        <Alerta tono="exito" titulo={encontrados}>
          En cada grupo todas las filas se parecen entre sí al menos {resumen.umbral}.
        </Alerta>
      )}

      {resumen.grupos_grandes > 0 && (
        <Alerta tono="aviso">
          Un grupo tiene {numero(resumen.mayor_grupo)} filas: puede que el umbral sea demasiado
          bajo o que la columna tenga un valor genérico.
        </Alerta>
      )}

      {/* Cifras sueltas, sin signos ni totales: no se suman entre sí (una fila
          sin dato no está en ningún grupo, y un grupo cuenta varias filas). */}
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Cifra etiqueta="Filas del archivo" valor={numero(resumen.filas)} />
        <Cifra etiqueta="Grupos" valor={numero(resumen.grupos)} />
        <Cifra etiqueta="Filas en grupos" valor={numero(resumen.filas_en_grupos)} />
        <Cifra
          etiqueta="Filas sin dato"
          valor={numero(resumen.filas_sin_dato)}
          alerta={resumen.filas_sin_dato > 0}
        />
      </dl>
      <p className="pie -mt-2">
        {numero(resumen.comparaciones)} comparaciones en {duracion(resumen.segundos_total)} ·{" "}
        {numero(resumen.unicos)} valores distintos
        {resumen.filas_sin_dato > 0 && " · las filas sin dato no se comparan"}
      </p>

      {resumen.grupos > 0 && (
        <Tarjeta
          titulo="Vista previa"
          descripcion={
            previa
              ? `${plural(previa.total, "fila", "filas")} ${filtro === "revisar" ? "en grupos por revisar" : "con posibles duplicados"}`
              : "Preparando…"
          }
          accion={
            <ControlSegmentado
              etiqueta="Qué grupos ver"
              opciones={[
                { valor: "todos", etiqueta: "Todos los grupos", cuenta: resumen.grupos },
                { valor: "revisar", etiqueta: "Por revisar", cuenta: resumen.grupos_revisar },
              ]}
              valor={filtro}
              onCambio={(valor) => despachar({ tipo: "filtro", valor })}
            />
          }
        >
          <TablaVistaPrevia
            columnas={previa?.columnas ?? []}
            filas={previa?.filas ?? []}
            agrupar
            vacio={
              filtro === "revisar"
                ? "No hay grupos por revisar: en todos, las filas se parecen entre sí."
                : "No hay filas que mostrar."
            }
          />
          {previa && previa.total > previa.filas.length && (
            <div className="mt-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <p className="pie">
                Se muestran las primeras {numero(previa.filas.length)} de {numero(previa.total)}{" "}
                filas. El archivo descargado las incluye todas.
              </p>
              <button
                type="button"
                onClick={vista.verMas}
                disabled={!vista.puedeVerMas}
                className="pulsable shrink-0 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno disabled:hidden"
              >
                Ver más
              </button>
            </div>
          )}
        </Tarjeta>
      )}

      <Tarjeta
        titulo="Descargar el resultado"
        descripcion="Las filas van agrupadas y, delante, cuatro columnas: GRUPO, PARECIDO, REVISAR y FILA_ORIGINAL (la fila en su archivo)."
      >
        <div className="flex flex-col gap-4">
          <ControlSegmentado
            etiqueta="Formato"
            opciones={[
              { valor: "xlsx", etiqueta: "Excel" },
              { valor: "csv", etiqueta: "CSV" },
            ]}
            valor={formato}
            onCambio={setFormato}
            desactivado={generando}
          />
          <ControlSegmentado
            etiqueta="Qué filas"
            opciones={[
              { valor: "duplicados", etiqueta: "Sólo las filas con duplicados" },
              { valor: "todas", etiqueta: "Todas las filas" },
            ]}
            valor={filas}
            onCambio={setFilas}
            desactivado={generando}
          />
        </div>
        <p className="pie mt-3">
          {filas === "todas"
            ? "Las filas sin duplicados van al final, con GRUPO vacío."
            : "Sólo las filas que están en algún grupo."}{" "}
          Cada descarga se genera en el momento y el archivo se borra del servidor al
          entregarlo.
        </p>
        <EsperaGeneracion generacion={generacion} />
        <div className="mt-4 flex flex-wrap items-center gap-x-3 border-t border-borde pt-4">
          <p className="pie mr-auto">¿Lo repetirá con otros archivos?</p>
          <GuardarConfiguracion
            nombreSugerido={
              estado.columnaExacta
                ? `Duplicados por ${estado.columna ?? ""} y ${estado.columnaExacta}`
                : `Duplicados por ${estado.columna ?? ""}`
            }
            construir={(nombre) => ({
              formato: "crucefuzzy-configuracion",
              version: 1,
              tarea: "duplicados",
              nombre,
              guardada: hoy(),
              duplicados: {
                columna: estado.columna ?? "",
                ...(estado.columnaExacta ? { columna_exacta: estado.columnaExacta } : {}),
                umbral: estado.umbral,
                algoritmo: estado.algoritmo,
                normalizacion: estado.normalizacion,
              },
            })}
          />
        </div>
      </Tarjeta>

      <AccionPrincipal>
        <Boton
          onClick={descargar}
          cargando={generando}
          icono={<Download size={15} />}
          disabled={generando || (filas === "duplicados" && resumen.grupos === 0)}
        >
          Descargar .{formato}
        </Boton>
      </AccionPrincipal>
    </div>
  );
}

function Cifra({
  etiqueta,
  valor,
  alerta = false,
}: {
  etiqueta: string;
  valor: string;
  alerta?: boolean;
}) {
  return (
    <div className="rounded-(--radius-tarjeta) bg-superficie px-4 py-3.5">
      <dt className="pie">{etiqueta}</dt>
      <dd
        className={`cifra mt-1 text-[1.75rem] leading-tight font-semibold ${alerta ? "text-alerta" : "text-tinta"}`}
      >
        {valor}
      </dd>
    </div>
  );
}
