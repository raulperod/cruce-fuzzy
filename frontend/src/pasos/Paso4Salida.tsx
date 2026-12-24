import { Download, FileDown } from "lucide-react";
import { useEffect, useState } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import { AccionPrincipal } from "../componentes/Pantalla";
import SelectorColumnas from "../componentes/SelectorColumnas";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import type { Accion, EstadoAsistente } from "../estado/asistente";
import { ErrorApi, api } from "../servicios/api";
import { duracion, numero, plural, porcentaje } from "../servicios/formato";
import type { FiltroEstado, RespuestaVistaPrevia } from "../tipos/api";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import { hoy } from "../servicios/configuracion";

interface Props {
  estado: EstadoAsistente;
  despachar: (accion: Accion) => void;
  /** Avisa de si se está preparando una descarga, para que el asistente
   *  bloquee la barra de pasos mientras tanto (salir la dejaría huérfana). */
  onEnMarcha?: (enMarcha: boolean) => void;
}

const AYUDA_FILTRO: Record<FiltroEstado, string> = {
  TODOS: "",
  CRUZADO: "",
  DUDOSO:
    "Cruzadas por poco: menos de 10 puntos sobre el umbral, de la menos parecida a la más. Son las que conviene revisar.",
  SIN_CRUCE:
    "En «Parecido», la puntuación de lo más parecido que había en B. Si muchas se quedan cerca del umbral, intente bajarlo.",
};

export default function Paso4Salida({ estado, despachar, onEnMarcha }: Props) {
  const [filtro, setFiltro] = useState<FiltroEstado>("TODOS");
  const [previa, setPrevia] = useState<RespuestaVistaPrevia | null>(null);
  const [formato, setFormato] = useState<"xlsx" | "csv">("xlsx");
  const { sesion, idTarea, resumen, salidaA, salidaB } = estado;

  // El archivo se genera en segundo plano y se sigue su progreso.
  const generacion = useGeneracion<"completo" | "sin_cruce">({
    consultar: (sesionActual, generacionActual) =>
      api.progresoSalida(sesionActual, idTarea!, generacionActual),
    recoger: (sesionActual, generacionActual) =>
      api.resultadoSalida(sesionActual, idTarea!, generacionActual),
    alDescargar: (motivo) => {
      if (motivo === "completo") despachar({ tipo: "descargado" });
    },
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el archivo.",
    sinContacto: "Se perdió el contacto con la preparación del archivo.",
  });
  const generando = generacion.motivo;
  useAvisarEnMarcha(generacion.enMarcha, onEnMarcha);
  const filtros: { valor: FiltroEstado; etiqueta: string; cuenta?: number }[] = [
    { valor: "TODOS", etiqueta: "Todas", cuenta: resumen?.filas_a },
    { valor: "CRUZADO", etiqueta: "Cruzadas", cuenta: resumen?.cruzadas },
    { valor: "DUDOSO", etiqueta: "Dudosas", cuenta: resumen?.dudosas },
    { valor: "SIN_CRUCE", etiqueta: "Sin cruce", cuenta: resumen?.sin_cruce },
  ];

  useEffect(() => {
    if (!sesion || !idTarea) return;
    let vigente = true;
    api
      .vistaPrevia(sesion, idTarea, {
        columnas_a: salidaA,
        columnas_b: salidaB,
        estado: filtro,
        limite: 20,
        desplazamiento: 0,
      })
      .then((datos) => {
        if (vigente) setPrevia(datos);
      })
      .catch((error) => {
        if (vigente) {
          despachar({
            tipo: "error",
            valor:
              error instanceof ErrorApi
                ? error.message
                : "No se pudo preparar la vista previa.",
          });
        }
      });
    return () => {
      vigente = false;
    };
  }, [sesion, idTarea, salidaA, salidaB, filtro, despachar]);

  function descargar(soloSinCruce: boolean) {
    despachar({ tipo: "error", valor: null });
    void generacion.generar(soloSinCruce ? "sin_cruce" : "completo", sesion!, (actual) =>
      api.generarSalida(actual, idTarea!, {
        columnas_a: salidaA,
        columnas_b: salidaB,
        formato,
        solo_sin_cruce: soloSinCruce,
      }),
    );
  }

  if (!resumen) return null;

  // Lo que la configuración en uso pedía de salida y no se pudo usar tal cual.
  const salidaConfig = (estado.configuracion?.columnas ?? []).filter(
    (c) => c.campo === "salida_a" || c.campo === "salida_b",
  );
  const ausentes = salidaConfig.filter((c) => c.estado === "ausente").map((c) => c.guardada);
  const cambiadas = salidaConfig.filter((c) => c.estado === "sugerida");
  const notaConfiguracion = [
    ausentes.length
      ? `La configuración incluía ${plural(ausentes.length, "columna que no está", "columnas que no están")} en este archivo: ${ausentes.join(", ")}.`
      : "",
    ...cambiadas.map((c) => `Se usó «${c.columna}» en lugar de «${c.guardada}».`),
    // Sin ninguna columna de salida utilizable en un lado, ese lado sale con
    // todas: se dice, para que no sorprenda en el archivo descargado.
    ...(["a", "b"] as const).map((lado) => {
      if (!estado.configuracion) return "";
      const delLado = salidaConfig.filter((c) => c.campo === `salida_${lado}`);
      const nombre = lado === "a" ? "A" : "B";
      if (delLado.length === 0) {
        return `La configuración no fijaba columnas de ${nombre}: se incluyen todas.`;
      }
      return delLado.every((c) => c.estado === "ausente")
        ? `Como ninguna de las de ${nombre} está, se incluyen todas.`
        : "";
    }),
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className="flex flex-col gap-5">
      {/* El veredicto primero: un porcentaje no dice si el resultado es bueno;
          lo que hay que hacer con él, sí. */}
      {resumen.dudosas > 0 ? (
        <Alerta
          tono="aviso"
          titulo={`Revise ${plural(resumen.dudosas, "fila", "filas")} antes de descargar`}
        >
          <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
            <span className="max-w-2xl">
              {resumen.dudosas === 1 ? "Se cruzó" : "Se cruzaron"} por menos de 10 puntos sobre
              el umbral: puede que no sea la misma persona o el mismo registro.
            </span>
            {filtro !== "DUDOSO" && (
              <button
                type="button"
                onClick={() => setFiltro("DUDOSO")}
                className="pulsable shrink-0 rounded-md px-2 py-1 font-medium text-acento hover:bg-relleno"
              >
                Ver {resumen.dudosas === 1 ? "la dudosa" : `las ${numero(resumen.dudosas)} dudosas`}
              </button>
            )}
          </span>
        </Alerta>
      ) : (
        <Alerta tono="exito" titulo="Todas las cruzadas pasaron el umbral con holgura">
          {resumen.sin_cruce > 0
            ? `${plural(resumen.sin_cruce, "fila se quedó", "filas se quedaron")} sin pareja; en la tabla se ve lo más parecido que había.`
            : "Todas las filas encontraron pareja."}
        </Alerta>
      )}

      {/* Las dudosas son parte de las cruzadas: se presentan dentro de su
          cifra, no al lado, para que las tarjetas no parezcan sumarse. */}
      <div className="grid gap-3 sm:grid-cols-2">
        <Cifra
          etiqueta={`Cruzadas, de ${numero(resumen.filas_a)} filas`}
          valor={numero(resumen.cruzadas)}
          detalle={`${porcentaje(resumen.porcentaje_cruce)}${
            resumen.dudosas > 0 ? ` · ${numero(resumen.dudosas)} por revisar` : ""
          }`}
          tono="exito"
        />
        <Cifra
          etiqueta="Sin cruce"
          valor={numero(resumen.sin_cruce)}
          detalle={resumen.sin_cruce > 0 ? "sin pareja en B" : "ninguna"}
        />
      </div>

      <p className="pie">
        {numero(resumen.comparaciones)} comparaciones en {duracion(resumen.segundos_total)} ·{" "}
        {numero(resumen.unicos_normalizados_a)} valores distintos en A contra{" "}
        {numero(resumen.unicos_normalizados_b)} en B
        {resumen.vacios_a > 0 && ` · ${numero(resumen.vacios_a)} filas de A sin valor`}
        {resumen.desplazadas_uno_a_uno > 0 &&
          ` · ${numero(resumen.desplazadas_uno_a_uno)} filas quedaron sin pareja por la asignación uno a uno`}
        {(resumen.sin_exacta_a > 0 || resumen.sin_exacta_b > 0) &&
          ` · ${plural(resumen.sin_exacta_a, "fila", "filas")} de A y ${numero(resumen.sin_exacta_b)} de B sin dato en la columna exacta`}
      </p>

      <Tarjeta
        titulo="Vista previa del resultado"
        descripcion={
          previa ? `${numero(previa.total)} filas con este filtro` : "Preparando…"
        }
        accion={
          <ControlSegmentado
            etiqueta="Filtrar filas"
            opciones={filtros}
            valor={filtro}
            onCambio={setFiltro}
          />
        }
      >
        {AYUDA_FILTRO[filtro] && (
          <div className="-mt-1 mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <p className="pie max-w-2xl">{AYUDA_FILTRO[filtro]}</p>
            <button
              type="button"
              onClick={() => despachar({ tipo: "paso", valor: 3 })}
              disabled={generacion.enMarcha}
              className="pulsable shrink-0 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno disabled:cursor-not-allowed disabled:text-tenue disabled:hover:bg-transparent"
            >
              Ajustar el umbral ({previa?.umbral ?? estado.umbral})
            </button>
          </div>
        )}
        <TablaVistaPrevia
          columnas={previa?.columnas ?? []}
          filas={previa?.filas ?? []}
          detalles={previa?.detalles}
          umbral={previa?.umbral ?? estado.umbral}
          columnasExactas={
            estado.columnasExactas.a && estado.columnasExactas.b
              ? { a: estado.columnasExactas.a, b: estado.columnasExactas.b }
              : undefined
          }
          resaltarEstado
          vacio={
            filtro === "DUDOSO"
              ? "Ninguna fila se cruzó por poco: todas pasaron el umbral con holgura."
              : "No hay filas con este filtro."
          }
        />
        {previa && previa.total > previa.filas.length && (
          <p className="pie mt-3">
            Se muestran las primeras {previa.filas.length} de {numero(previa.total)} filas. El
            archivo descargado las incluye todas.
          </p>
        )}
      </Tarjeta>

      {notaConfiguracion && <Alerta tono="aviso">{notaConfiguracion}</Alerta>}

      <div className="grid gap-5 lg:grid-cols-2">
        <SelectorColumnas
          titulo="Columnas del Archivo A"
          columnas={estado.archivos.a?.columnas ?? []}
          seleccionadas={salidaA}
          onCambio={(valor) => despachar({ tipo: "salida", ranura: "a", valor })}
          desactivado={generacion.enMarcha}
        />
        <SelectorColumnas
          titulo="Columnas del Archivo B"
          columnas={estado.archivos.b?.columnas ?? []}
          seleccionadas={salidaB}
          onCambio={(valor) => despachar({ tipo: "salida", ranura: "b", valor })}
          desactivado={generacion.enMarcha}
        />
      </div>

      <Alerta tono="info">
        El archivo descargado añade al final tres columnas: <strong>PUNTUACION</strong> (el
        parecido, de 0 a 100), <strong>ESTADO</strong> y <strong>VALOR_COMPARADO_B</strong>. En
        la vista previa van primero, como «Parecido», «Estado» y «Comparado con (B)», para que
        se vean sin desplazarse. Las columnas con el mismo nombre en los dos archivos se
        distinguen con los prefijos <strong>A_</strong> y <strong>B_</strong>.
      </Alerta>

      <Tarjeta
        titulo="Descargar el resultado"
        descripcion="El archivo lleva todas las filas con las columnas elegidas arriba."
      >
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm">
            <span className="text-tenue">Formato</span>
            <select
              value={formato}
              onChange={(evento) => setFormato(evento.target.value as "xlsx" | "csv")}
              disabled={generando !== null}
              className="rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm font-medium"
            >
              <option value="xlsx">Excel (.xlsx)</option>
              <option value="csv">CSV (.csv)</option>
            </select>
          </label>

          <Boton
            tono="secundario"
            onClick={() => descargar(true)}
            cargando={generando === "sin_cruce"}
            icono={<FileDown size={15} />}
            disabled={generando !== null || resumen.sin_cruce === 0}
          >
            Sólo las {numero(resumen.sin_cruce)} sin cruce
          </Boton>
        </div>
        <p className="pie mt-3">
          Cada descarga se genera en el momento y el archivo se borra del servidor al
          entregarlo.
        </p>
        <EsperaGeneracion generacion={generacion} />
        {/* Repetir el mismo cruce el mes que viene: se guarda aquí, donde ya se
            vio que la configuración da un buen resultado. */}
        <div className="mt-4 flex flex-wrap items-center gap-x-3 border-t border-borde pt-4">
          <p className="pie mr-auto">¿Lo repetirá con otros archivos?</p>
          <GuardarConfiguracion
            nombreSugerido={`Cruce ${estado.columnas.a ?? ""} ↔ ${estado.columnas.b ?? ""}`}
            construir={(nombre) => ({
              formato: "crucefuzzy-configuracion",
              version: 1,
              tarea: "cruce",
              nombre,
              guardada: hoy(),
              cruce: {
                columna_a: estado.columnas.a ?? "",
                columna_b: estado.columnas.b ?? "",
                ...(estado.columnasExactas.a && estado.columnasExactas.b
                  ? {
                      columna_exacta_a: estado.columnasExactas.a,
                      columna_exacta_b: estado.columnasExactas.b,
                    }
                  : {}),
                umbral: estado.umbral,
                algoritmo: estado.algoritmo,
                normalizacion: estado.normalizacion,
                permitir_multiples: estado.permitirMultiples,
                salida_a: salidaA,
                salida_b: salidaB,
              },
            })}
          />
        </div>
      </Tarjeta>

      <AccionPrincipal>
        <Boton
          onClick={() => descargar(false)}
          cargando={generando === "completo"}
          icono={<Download size={15} />}
          disabled={generando !== null || salidaA.length + salidaB.length === 0}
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
  detalle,
  tono = "neutro",
}: {
  etiqueta: string;
  valor: string;
  /** Una línea pequeña junto a la cifra, p. ej. el porcentaje. */
  detalle?: string;
  tono?: "neutro" | "exito" | "alerta" | "acento";
}) {
  const colores = {
    neutro: "text-tinta",
    exito: "text-exito",
    alerta: "text-alerta",
    acento: "text-acento",
  };
  return (
    <div className="rounded-(--radius-tarjeta) bg-superficie px-4 py-3.5">
      <p className="pie">{etiqueta}</p>
      <p className="mt-1 flex flex-wrap items-baseline gap-x-2">
        <span className={`cifra text-[1.75rem] leading-tight font-semibold ${colores[tono]}`}>
          {valor}
        </span>
        {detalle && <span className="pie">{detalle}</span>}
      </p>
    </div>
  );
}
