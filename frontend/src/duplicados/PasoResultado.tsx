import { Download } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import Cifra from "../componentes/Cifra";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import Etiqueta from "../componentes/Etiqueta";
import { AccionPrincipal } from "../componentes/Pantalla";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import { useVistaPorPartes } from "../componentes/useVistaPorPartes";
import {
  type Accion,
  type EstadoDuplicados,
  MAX_DECISIONES,
  conDecision,
  depuracionDe,
  sinDecision,
} from "../estado/duplicados";
import { limpiezaParaGuardar } from "../servicios/abreviaturas";
import { ErrorApi, apiDuplicados } from "../servicios/api";
import { hoy } from "../servicios/configuracion";
import { duracion, numero, plural } from "../servicios/formato";
import type {
  ConteosDepuracion,
  DecisionGrupo,
  FilasSalida,
  VistaPreviaDuplicados,
} from "../tipos/duplicados";
import PanelGrupo from "./PanelGrupo";
import ReglaConservar from "./ReglaConservar";

interface Props {
  estado: EstadoDuplicados;
  despachar: (accion: Accion) => void;
  /** Avisa de si se está preparando la descarga, para que el asistente
   *  bloquee la barra de pasos mientras tanto (salir la dejaría huérfana). */
  onEnMarcha?: (enMarcha: boolean) => void;
}

const EXPLICACIONES: Record<FilasSalida, string> = {
  duplicados: "Sólo las filas que están en algún grupo.",
  todas: "Las filas sin duplicados van al final, con GRUPO vacío.",
  depurado: "Su archivo sin las filas que se quitan, con las mismas columnas y el mismo orden.",
  quitadas: "Sólo las filas que se quitan, y cuáles se conservaron en su lugar.",
};

export default function PasoResultado({ estado, despachar, onEnMarcha }: Props) {
  const { sesion, idTarea, resumen, filtro, regla, columnaFecha, decisiones, formato } = estado;
  const filas = estado.filasSalida;
  // Van aparte de la lista: tras decidir cambian ellas y no se vuelve a pedir.
  const [cifras, setCifras] = useState<{
    conteos: ConteosDepuracion;
    siguiente: number | null;
  } | null>(null);
  /** El grupo que se revisa, por su número: la lista puede cambiar debajo. */
  const [grupo, setGrupo] = useState<number | null>(null);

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

  const clave =
    sesion && idTarea && resumen && resumen.grupos > 0
      ? JSON.stringify([sesion, idTarea, filtro, regla, columnaFecha])
      : null;
  const vista = useVistaPorPartes<VistaPreviaDuplicados>(
    clave,
    (desplazamiento, limite) =>
      apiDuplicados.vistaPrevia(sesion!, idTarea!, {
        ...depuracionDe(estado),
        filtro,
        limite,
        desplazamiento,
      }),
    (error) =>
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo preparar la vista previa.",
      }),
    { maximo: 5000, alLlegar: setCifras },
  );
  const previa = vista.datos;
  // Con otra lista en camino, lo que se ve es de la regla anterior.
  const conteos = vista.alDia ? cifras?.conteos : undefined;
  // Éstos no dependen de la regla: valen aunque haya otra en camino.
  const pendientes = cifras?.conteos.pendientes ?? resumen?.grupos_revisar ?? 0;
  const sePuedeRevisar = vista.alDia && !vista.pidiendo && !generando;

  /** Sólo se guarda si el servidor la acepta; si no, devuelve el motivo. */
  async function decidir(numeroGrupo: number, decision: DecisionGrupo | null) {
    const nuevas = decision
      ? conDecision(decisiones, decision)
      : sinDecision(decisiones, numeroGrupo);
    if (nuevas.length > MAX_DECISIONES) {
      return `Ya decidió ${numero(MAX_DECISIONES)} grupos, el máximo por búsqueda. Descargue el resultado y siga en Excel.`;
    }
    try {
      const datos = await apiDuplicados.vistaPrevia(sesion!, idTarea!, {
        ...depuracionDe({ ...estado, decisiones: nuevas }),
        filtro,
        grupo: numeroGrupo,
        limite: 1,
        desplazamiento: 0,
      });
      const porRevisar = Boolean(datos.filas[0]?.[2]);
      const conserva = (fila: number) =>
        decision
          ? decision.todas || decision.conservar.includes(fila)
          : porRevisar || fila === datos.propuesta;
      vista.actualizar((antes) => ({
        ...antes,
        detalles: antes.detalles.map((d) =>
          d.grupo === numeroGrupo
            ? { ...d, conserva: conserva(d.fila), decidido: decision !== null }
            : d,
        ),
      }));
      setCifras({
        conteos: datos.conteos,
        // El servidor no cuenta el grupo pedido, y al deshacerlo vuelve a estar pendiente.
        siguiente: datos.siguiente ?? (!decision && porRevisar ? numeroGrupo : null),
      });
      despachar({ tipo: "decisiones", idTarea: idTarea!, valor: nuevas });
      // De un grupo por revisar se pasa al siguiente; de otro, se vuelve a la lista.
      if (decision) setGrupo(porRevisar ? datos.siguiente : null);
      return null;
    } catch (error) {
      return error instanceof ErrorApi ? error.message : "No se pudo aplicar la decisión.";
    }
  }

  function descargar() {
    despachar({ tipo: "error", valor: null });
    void generacion.generar("descarga", sesion!, (actual) =>
      apiDuplicados.generarSalida(actual, idTarea!, { ...depuracionDe(estado), formato, filas }),
    );
  }

  if (!resumen) return null;

  const ajustarUmbral = (
    <Boton
      tono="sutil"
      tamano="compacto"
      onClick={() => despachar({ tipo: "paso", valor: 3 })}
      disabled={generando}
      className="shrink-0"
    >
      Ajustar el umbral
    </Boton>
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
      ) : pendientes > 0 ? (
        <Alerta
          tono="aviso"
          titulo={`${encontrados} · revise ${plural(pendientes, "grupo", "grupos")}`}
        >
          <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
            <span className="max-w-2xl">
              {pendientes === 1
                ? "En un grupo no todos se parecen entre sí, o tiene demasiadas filas: puede que junte a personas distintas."
                : "En esos grupos no todos se parecen entre sí, o tienen demasiadas filas: puede que junten a personas distintas."}{" "}
              Mientras no decida, el archivo depurado conserva todas sus filas.
            </span>
            {cifras?.siguiente != null && (
              <Boton
                tono="sutil"
                tamano="compacto"
                onClick={() => setGrupo(cifras.siguiente)}
                disabled={!sePuedeRevisar}
                className="shrink-0"
              >
                {pendientes === 1 ? "Revisar el grupo pendiente" : "Revisar los grupos pendientes"}
              </Boton>
            )}
          </span>
        </Alerta>
      ) : (
        <Alerta tono="exito" titulo={encontrados}>
          {resumen.grupos_revisar > 0
            ? "Ya decidió todos los grupos que había que revisar."
            : `En cada grupo todas las filas se parecen entre sí al menos ${resumen.umbral}.`}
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
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Cifra etiqueta="Filas del archivo" valor={numero(resumen.filas)} />
        <Cifra etiqueta="Grupos" valor={numero(resumen.grupos)} />
        <Cifra etiqueta="Filas en grupos" valor={numero(resumen.filas_en_grupos)} />
        <Cifra
          etiqueta="Filas sin dato"
          valor={numero(resumen.filas_sin_dato)}
          tono={resumen.filas_sin_dato > 0 ? "alerta" : "neutro"}
        />
      </div>
      <p className="pie -mt-2">
        Búsqueda en {duracion(resumen.segundos_total)} · {numero(resumen.unicos)} valores distintos
        {resumen.filas_sin_dato > 0 && " · las filas sin dato no se comparan"}
      </p>

      {resumen.grupos > 0 && (
        <Tarjeta
          titulo="Qué fila se conserva"
          descripcion="De cada grupo queda una fila; las demás se quitan del archivo depurado. Puede cambiarlo grupo por grupo con «Ver grupo»."
        >
          {estado.avisoRegla && (
            <div className="mb-3">
              <Alerta tono="aviso">{estado.avisoRegla}</Alerta>
            </div>
          )}
          <ReglaConservar
            regla={regla}
            columnaFecha={columnaFecha}
            columnas={estado.archivo?.columnas ?? []}
            onCambio={(valor, columna) =>
              despachar({ tipo: "regla", valor, columnaFecha: columna })
            }
            desactivado={generando}
          />
          <p role="status" className="mt-3 text-sm">
            {conteos
              ? `Se quitarán ${numero(conteos.quitadas)} de ${plural(resumen.filas, "fila", "filas")}; quedan ${numero(conteos.quedan)}.` +
                (conteos.decididos > 0
                  ? ` ${plural(conteos.decididos, "grupo decidido", "grupos decididos")} a mano.`
                  : "") +
                (conteos.sin_fecha > 0
                  ? ` En ${plural(conteos.sin_fecha, "grupo", "grupos")} ninguna fila tiene fecha: ahí se propone la más completa.`
                  : "")
              : estado.error
                ? "Con esta regla no se pudo calcular: elija otra, u otra columna."
                : "Preparando…"}
          </p>
        </Tarjeta>
      )}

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
            delante={{
              titulo: "Al depurar",
              celda: (posicion) => {
                const detalle = previa!.detalles[posicion];
                const primera = previa!.detalles[posicion - 1]?.grupo !== detalle.grupo;
                const sinDecidir = !detalle.decidido && Boolean(previa!.filas[posicion][2]);
                return (
                  <span className="flex items-center gap-1.5 max-sm:flex-col max-sm:items-start">
                    {vista.alDia && (
                      <Etiqueta
                        tono={sinDecidir ? "alerta" : detalle.conserva ? "exito" : "neutro"}
                        titulo={
                          sinDecidir
                            ? "Se conserva hasta que decida este grupo"
                            : detalle.decidido
                              ? "Lo decidió una persona"
                              : "Lo propone la regla"
                        }
                      >
                        {sinDecidir ? "Sin decidir" : detalle.conserva ? "Se conserva" : "Se quita"}
                        {detalle.decidido && " · a mano"}
                      </Etiqueta>
                    )}
                    {primera && (
                      <Boton
                        tono="sutil"
                        tamano="compacto"
                        onClick={() => setGrupo(detalle.grupo)}
                        disabled={!sePuedeRevisar}
                        className="ml-auto max-sm:ml-0"
                      >
                        Ver grupo
                        <span className="sr-only"> {detalle.grupo}</span>
                      </Boton>
                    )}
                  </span>
                );
              },
            }}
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
              <Boton
                tono="sutil"
                tamano="compacto"
                onClick={vista.verMas}
                disabled={!vista.puedeVerMas}
                className="shrink-0 disabled:hidden"
              >
                Ver más
              </Boton>
            </div>
          )}
        </Tarjeta>
      )}
      <PanelGrupo
        grupo={grupo}
        decision={decisiones.find((d) => d.grupo === grupo)}
        pedir={(pedido, desplazamiento, limite) =>
          apiDuplicados.vistaPrevia(sesion!, idTarea!, {
            ...depuracionDe(estado),
            filtro,
            grupo: pedido,
            limite,
            desplazamiento,
          })
        }
        onDecidir={decidir}
        onIr={setGrupo}
        onCerrar={() => setGrupo(null)}
      />

      <Tarjeta
        titulo="Descargar el resultado"
        descripcion={
          filas === "depurado"
            ? formato === "xlsx"
              ? "El archivo ya depurado y, en la hoja «Quitadas», cada fila quitada con las que se conservaron en su lugar."
              : "El archivo ya depurado. Un CSV no tiene hojas: las filas quitadas se descargan aparte."
            : filas === "quitadas"
              ? "Las filas quitadas y, delante, cuatro columnas: FILA_ORIGINAL, GRUPO, SE_CONSERVO y DECISION."
              : "Las filas van agrupadas y, delante, cuatro columnas: GRUPO, PARECIDO, REVISAR y FILA_ORIGINAL (la fila en su archivo)."
        }
      >
        <div className="flex flex-col gap-4">
          <ControlSegmentado
            etiqueta="Formato"
            rotulo="Formato"
            opciones={[
              { valor: "xlsx", etiqueta: "Excel" },
              { valor: "csv", etiqueta: "CSV" },
            ]}
            valor={formato}
            onCambio={(valor) => despachar({ tipo: "salida", formato: valor, filas })}
            desactivado={generando}
          />
          <ControlSegmentado
            etiqueta="Qué descargar"
            rotulo="Qué descargar"
            opciones={[
              { valor: "duplicados", etiqueta: "Sólo las filas con duplicados" },
              { valor: "todas", etiqueta: "Todas las filas" },
              { valor: "depurado", etiqueta: "Archivo depurado" },
              ...(formato === "csv"
                ? [{ valor: "quitadas" as const, etiqueta: "Las filas quitadas" }]
                : []),
            ]}
            valor={filas}
            onCambio={(valor) => despachar({ tipo: "salida", formato, filas: valor })}
            desactivado={generando}
          />
        </div>
        <p className="pie mt-3">
          {EXPLICACIONES[filas]}{" "}
          {(filas === "depurado" || filas === "quitadas") &&
            pendientes > 0 &&
            (pendientes === 1
              ? "Falta 1 grupo por revisar: de él no se quita nada. "
              : `Faltan ${numero(pendientes)} grupos por revisar: de ellos no se quita nada. `)}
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
                normalizacion: limpiezaParaGuardar(estado.normalizacion),
                regla,
                ...(columnaFecha ? { columna_fecha: columnaFecha } : {}),
              },
            })}
          />
        </div>
      </Tarjeta>

      {/* Siempre en el DOM, para que el lector de pantalla anuncie la descarga. */}
      <p role="status" className="pie text-center text-balance empty:hidden">
        {estado.descargado && !generando
          ? "Archivo descargado. Búsquelo en su carpeta de Descargas."
          : null}
      </p>

      <AccionPrincipal>
        <Boton
          onClick={descargar}
          cargando={generando}
          icono={<Download size={15} />}
          disabled={
            generando ||
            (filas === "duplicados" && resumen.grupos === 0) ||
            (filas === "quitadas" && !conteos?.quitadas)
          }
        >
          Descargar .{formato}
        </Boton>
      </AccionPrincipal>
    </div>
  );
}
