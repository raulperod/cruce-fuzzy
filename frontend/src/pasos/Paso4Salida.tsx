import { Download, FileDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import PanelRevision from "../componentes/PanelRevision";
import { AccionPrincipal } from "../componentes/Pantalla";
import SelectorColumnas from "../componentes/SelectorColumnas";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import { useVistaPorPartes } from "../componentes/useVistaPorPartes";
import {
  type Accion,
  type EstadoAsistente,
  MAX_DECISIONES,
  conDecision,
  sinDecision,
} from "../estado/asistente";
import { limpiezaParaGuardar } from "../servicios/abreviaturas";
import { ErrorApi, api } from "../servicios/api";
import { duracion, numero, plural, porcentaje } from "../servicios/formato";
import type {
  ConteosCruce,
  Decision,
  DetalleFilaPrevia,
  FiltroEstado,
  RespuestaVistaPrevia,
} from "../tipos/api";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import { hoy } from "../servicios/configuracion";
import { columnasDeCadaDato, datosParaEnviar, nombresDatos } from "../servicios/datosCruce";

/** La fila que se está revisando. */
interface Revisando {
  detalle: DetalleFilaPrevia;
  /** Se vino desde esta otra, porque la de B que quería ya es la pareja de ésta: al
   *  acabar se vuelve a ella. */
  origen?: DetalleFilaPrevia;
}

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
  INCOMPLETO:
    "Cruzadas sin poder comparar todos los datos, porque alguno faltaba en una de las dos filas. Su parecido sale de los demás.",
  REVISADO: "Las filas que decidió a mano. El archivo lo dice en la columna REVISION.",
};

export default function Paso4Salida({ estado, despachar, onEnMarcha }: Props) {
  const [filtro, setFiltro] = useState<FiltroEstado>("TODOS");
  // Cómo va el resultado. Aparte de la lista: las páginas siguientes se piden con las
  // decisiones que había al abrirla y traerían unas cifras atrasadas.
  const [conteos, setConteos] = useState<ConteosCruce | null>(null);
  // La fila y no su posición: si llegara otra lista, el panel cambiaría de persona solo.
  const [revisando, setRevisando] = useState<Revisando | null>(null);
  /** Aviso al llegar al final de la lista; nulo si no se ha llegado. */
  const [finDeLista, setFinDeLista] = useState<string | null>(null);
  /** Desde qué posición se busca la siguiente fila sin decidir. */
  const [buscandoDesde, setBuscandoDesde] = useState<number | null>(null);
  const [formato, setFormato] = useState<"xlsx" | "csv">("xlsx");
  const { sesion, idTarea, resumen, salidaA, salidaB, decisiones } = estado;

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
  const cruzadas = conteos?.cruzadas ?? resumen?.cruzadas ?? 0;
  const sinCruce = conteos?.sin_cruce ?? resumen?.sin_cruce ?? 0;
  const dudosas = resumen?.dudosas ?? 0;
  const porRevisar = dudosas - (conteos?.dudosas_revisadas ?? 0);
  const datos = columnasDeCadaDato(estado);
  const varios = datos.length > 1;
  const nombres = nombresDatos(estado);
  const filtros: { valor: FiltroEstado; etiqueta: string; cuenta?: number }[] = [
    { valor: "TODOS", etiqueta: "Todas", cuenta: resumen?.filas_a },
    { valor: "CRUZADO", etiqueta: "Cruzadas", cuenta: cruzadas },
    { valor: "DUDOSO", etiqueta: "Dudosas", cuenta: dudosas },
    { valor: "SIN_CRUCE", etiqueta: "Sin cruce", cuenta: sinCruce },
    ...(varios
      ? [
          {
            valor: "INCOMPLETO" as const,
            etiqueta: "Faltó un dato",
            cuenta: conteos?.incompletas ?? 0,
          },
        ]
      : []),
    // Sólo con decisiones, pero sin quitarlo mientras se está en él.
    ...(decisiones.length || filtro === "REVISADO"
      ? [{ valor: "REVISADO" as const, etiqueta: "Revisadas", cuenta: decisiones.length }]
      : []),
  ];

  // Con las que había al abrir la lista. Si una página siguiente llevara las de ahora,
  // «Sin cruce» ya no contaría las rescatadas mientras tanto y se saltaría otras tantas.
  const alAbrir = useRef<Decision[]>(decisiones);
  const clave =
    sesion && idTarea ? JSON.stringify([sesion, idTarea, filtro, salidaA, salidaB]) : null;
  const vista = useVistaPorPartes<RespuestaVistaPrevia>(
    clave,
    (desplazamiento, limite) => {
      if (desplazamiento === 0) alAbrir.current = decisiones;
      return api.vistaPrevia(sesion!, idTarea!, {
        columnas_a: salidaA,
        columnas_b: salidaB,
        estado: filtro,
        limite,
        desplazamiento,
        decisiones: alAbrir.current,
      });
    },
    (error) => {
      // Sin esto, buscar la siguiente fila volvería a pedir la misma página sin parar.
      setBuscandoDesde(null);
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo preparar la vista previa.",
      });
    },
    { primera: 20, maximo: MAX_DECISIONES, alLlegar: (datos) => setConteos(datos.conteos) },
  );
  const previa = vista.datos;
  const detalles = previa?.detalles;

  // Pasa a la siguiente fila sin decidir; al final de lo cargado, pide más.
  const { alDia, puedeVerMas, pidiendo, verMas } = vista;
  useEffect(() => {
    if (buscandoDesde === null || !detalles || !alDia || pidiendo) return;
    const siguiente = detalles.findIndex((d, i) => i >= buscandoDesde && d.revision === null);
    if (siguiente < 0 && puedeVerMas) {
      setBuscandoDesde(detalles.length);
      verMas();
      return;
    }
    setBuscandoDesde(null);
    setRevisando(siguiente < 0 ? null : { detalle: detalles[siguiente] });
    const saltadas = detalles.filter((d) => d.revision === null).length;
    setFinDeLista(
      siguiente >= 0
        ? null
        : saltadas > 0
          ? `Llegó al final de la lista. Más arriba quedan ${plural(saltadas, "fila", "filas")} sin revisar.`
          : "Ya revisó todas las filas de esta lista.",
    );
  }, [buscandoDesde, detalles, alDia, pidiendo, puedeVerMas, verMas]);

  function cambiarFiltro(valor: FiltroEstado) {
    setFinDeLista(null);
    setFiltro(valor);
  }

  /** Lo que se ve de una fila tal como queda con esas decisiones. */
  const pedirFila = (fila: number, con: Decision[]) =>
    api.vistaPrevia(sesion!, idTarea!, {
      columnas_a: salidaA,
      columnas_b: salidaB,
      estado: filtro,
      limite: 1,
      desplazamiento: 0,
      decisiones: con,
      fila,
    });

  const enLista = (fila: number) => detalles?.findIndex((d) => d.indice_a === fila) ?? -1;

  /** De vuelta a la fila desde la que se vino, o a la siguiente sin decidir. */
  function seguir({ detalle, origen }: Revisando) {
    if (origen) setRevisando({ detalle: origen });
    else setBuscandoDesde(enLista(detalle.indice_a) + 1);
  }

  /** Sólo se guarda si el servidor la acepta; si no, devuelve el motivo. Mientras tanto el
   *  panel no se deja cerrar: nada más puede cambiar las decisiones ni la lista. */
  async function decidir(actual: Revisando, decision: Decision | null): Promise<string | null> {
    const fila = actual.detalle.indice_a;
    const nuevas = decision ? conDecision(decisiones, decision) : sinDecision(decisiones, fila);
    if (nuevas.length > MAX_DECISIONES) {
      return `Ya decidió ${numero(MAX_DECISIONES)} filas, el máximo por cruce. Descargue el resultado y siga en Excel.`;
    }
    try {
      const datos = await pedirFila(fila, nuevas);
      vista.reemplazar(enLista(fila), datos);
      setConteos(datos.conteos);
      despachar({ tipo: "decisiones", valor: nuevas });
      // Antes de seguir: si no se pudieran cargar más filas, se queda en ésta, ya decidida.
      setRevisando({ ...actual, detalle: datos.detalles[0] });
      if (decision) seguir(actual);
      return null;
    } catch (error) {
      return error instanceof ErrorApi ? error.message : "No se pudo aplicar la decisión.";
    }
  }

  /** Abre la fila que tiene ocupada la de B, que puede no estar entre las cargadas. */
  async function revisarOtra(actual: Revisando, fila: number): Promise<string | null> {
    try {
      const datos = await pedirFila(fila, decisiones);
      setRevisando({ detalle: datos.detalles[0], origen: actual.detalle });
      return null;
    } catch (error) {
      return error instanceof ErrorApi ? error.message : "No se pudo abrir esa fila.";
    }
  }

  function descargar(soloSinCruce: boolean) {
    despachar({ tipo: "error", valor: null });
    void generacion.generar(soloSinCruce ? "sin_cruce" : "completo", sesion!, (actual) =>
      api.generarSalida(actual, idTarea!, {
        columnas_a: salidaA,
        columnas_b: salidaB,
        formato,
        solo_sin_cruce: soloSinCruce,
        decisiones,
      }),
    );
  }

  if (!resumen) return null;

  const columnasExactas =
    estado.columnasExactas.a && estado.columnasExactas.b
      ? { a: estado.columnasExactas.a, b: estado.columnasExactas.b }
      : undefined;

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
      {porRevisar > 0 ? (
        <Alerta
          tono="aviso"
          titulo={
            porRevisar < dudosas
              ? `Faltan ${numero(porRevisar)} de ${numero(dudosas)} por revisar`
              : `Revise ${plural(dudosas, "fila", "filas")} antes de descargar`
          }
        >
          <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
            <span className="max-w-2xl">
              {dudosas === 1 ? "Se cruzó" : "Se cruzaron"} por menos de 10 puntos sobre
              el umbral: puede que no sea la misma persona o el mismo registro.
            </span>
            {filtro !== "DUDOSO" && (
              <button
                type="button"
                onClick={() => cambiarFiltro("DUDOSO")}
                className="pulsable shrink-0 rounded-md px-2 py-1 font-medium text-acento hover:bg-relleno"
              >
                Ver {dudosas === 1 ? "la dudosa" : `las ${numero(dudosas)} dudosas`}
              </button>
            )}
          </span>
        </Alerta>
      ) : (
        <Alerta
          tono="exito"
          titulo={
            dudosas > 0
              ? `Ya revisó ${dudosas === 1 ? "la dudosa" : `las ${numero(dudosas)} dudosas`}`
              : "Todas las cruzadas pasaron el umbral con holgura"
          }
        >
          {sinCruce > 0
            ? `${plural(sinCruce, "fila se quedó", "filas se quedaron")} sin pareja; en la tabla se ve lo más parecido que había.`
            : "Todas las filas encontraron pareja."}
        </Alerta>
      )}

      {/* Las dudosas son parte de las cruzadas: se presentan dentro de su
          cifra, no al lado, para que las tarjetas no parezcan sumarse. */}
      <div className="grid gap-3 sm:grid-cols-2">
        <Cifra
          etiqueta={`Cruzadas, de ${numero(resumen.filas_a)} filas`}
          valor={numero(cruzadas)}
          detalle={`${porcentaje(resumen.filas_a ? (100 * cruzadas) / resumen.filas_a : 0)}${
            porRevisar > 0 ? ` · ${numero(porRevisar)} por revisar` : ""
          }`}
          tono="exito"
        />
        <Cifra
          etiqueta="Sin cruce"
          valor={numero(sinCruce)}
          detalle={sinCruce > 0 ? "sin pareja en B" : "ninguna"}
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
            onCambio={cambiarFiltro}
          />
        }
      >
        {AYUDA_FILTRO[filtro] && (
          <div className="-mt-1 mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <p className="pie max-w-2xl">
              {AYUDA_FILTRO[filtro]}
              {filtro === "DUDOSO" &&
                dudosas > porRevisar &&
                ` ${numero(dudosas - porRevisar)} de ${numero(dudosas)} revisadas.`}
            </p>
            {(filtro === "DUDOSO" || filtro === "SIN_CRUCE") && (
              <button
                type="button"
                onClick={() => despachar({ tipo: "paso", valor: 3 })}
                disabled={generacion.enMarcha}
                className="pulsable shrink-0 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno disabled:cursor-not-allowed disabled:text-tenue disabled:hover:bg-transparent"
              >
                Ajustar el umbral ({previa?.umbral ?? estado.umbral})
              </button>
            )}
          </div>
        )}
        <TablaVistaPrevia
          columnas={previa?.columnas ?? []}
          filas={previa?.filas ?? []}
          detalles={previa?.detalles}
          umbral={previa?.umbral ?? estado.umbral}
          columnasExactas={columnasExactas}
          nombresDatos={nombres}
          resaltarEstado
          onRevisar={
            // Con otra lista en camino, la que se ve ya no es la del filtro.
            generacion.enMarcha || !alDia
              ? undefined
              : (posicion) => setRevisando({ detalle: detalles![posicion] })
          }
          vacio={
            filtro === "DUDOSO"
              ? "Ninguna fila se cruzó por poco: todas pasaron el umbral con holgura."
              : filtro === "INCOMPLETO"
                ? "A ninguna de las cruzadas le faltó un dato."
                : "No hay filas con este filtro."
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
              onClick={verMas}
              disabled={!puedeVerMas}
              className="pulsable shrink-0 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno disabled:hidden"
            >
              Ver más
            </button>
          </div>
        )}
        <p role="status" className="pie mt-3 empty:hidden">
          {finDeLista}
        </p>
        <PanelRevision
          sesion={sesion!}
          tarea={idTarea!}
          detalle={revisando?.detalle ?? null}
          avance={
            revisando && enLista(revisando.detalle.indice_a) >= 0
              ? `Fila ${numero(enLista(revisando.detalle.indice_a) + 1)} de ${numero(previa?.total ?? 0)}`
              : "Una fila de fuera de esta lista"
          }
          vieneDeOtra={revisando?.origen !== undefined}
          pasando={buscandoDesde !== null}
          columnasA={salidaA}
          columnasB={salidaB}
          comparadas={{ a: datos[0].a.join(" + "), b: datos[0].b.join(" + ") }}
          nombresDatos={nombres}
          buscarPor={datos.map((dato) => dato.b.join(" + ")).join(", ")}
          exactas={columnasExactas}
          decisiones={decisiones}
          onDecidir={(decision) => decidir(revisando!, decision)}
          onRevisarOtra={(fila) => revisarOtra(revisando!, fila)}
          onSaltar={() => seguir(revisando!)}
          onCerrar={() => {
            setRevisando(null);
            // Si buscaba la siguiente, que no se vuelva a abrir solo.
            setBuscandoDesde(null);
          }}
        />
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
        {varios && (
          <>
            {" "}
            Como comparó varios datos, lleva además el parecido de cada uno (
            {nombres.map((nombre, indice) => (
              <span key={nombre}>
                {indice > 0 && ", "}
                <strong className="break-words">PARECIDO_{nombre}</strong>
              </span>
            ))}
            ) y <strong>DATOS_COMPARADOS</strong>, que dice cuántos tenían las dos filas.
          </>
        )}
        {decisiones.length > 0 && (
          <>
            {" "}
            Como decidió {plural(decisiones.length, "fila", "filas")} a mano, lleva además{" "}
            <strong>REVISION</strong>, que dice cuáles.
          </>
        )}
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
            disabled={generando !== null || sinCruce === 0}
          >
            Sólo las {numero(sinCruce)} sin cruce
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
                ...datosParaEnviar(estado),
                ...(estado.columnasExactas.a && estado.columnasExactas.b
                  ? {
                      columna_exacta_a: estado.columnasExactas.a,
                      columna_exacta_b: estado.columnasExactas.b,
                    }
                  : {}),
                umbral: estado.umbral,
                algoritmo: estado.algoritmo,
                normalizacion: limpiezaParaGuardar(estado.normalizacion),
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
