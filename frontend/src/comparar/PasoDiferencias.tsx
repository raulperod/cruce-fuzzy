import { Download, Paintbrush } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import Cifra from "../componentes/Cifra";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import { AccionPrincipal } from "../componentes/Pantalla";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha, useSondeo } from "../componentes/useSondeo";
import { useVistaPorPartes } from "../componentes/useVistaPorPartes";
import type { Accion, EstadoComparar } from "../estado/comparar";
import { ErrorApi, api, apiComparacion } from "../servicios/api";
import { hoy } from "../servicios/configuracion";
import { duracion, numero, plural } from "../servicios/formato";
import type { Progreso, RespuestaVistaPrevia } from "../tipos/api";
import type { ResumenComparacion } from "../tipos/comparacion";

interface Props {
  estado: EstadoComparar;
  despachar: (accion: Accion) => void;
  /** Avisa de si la copia marcada o el informe están en marcha, para que el
   *  asistente bloquee la barra de pasos mientras tanto (salir los dejaría
   *  huérfanos). */
  onEnMarcha?: (enMarcha: boolean) => void;
}


/** «El archivo nuevo cambió 37 celdas en 12 filas, añadió 3 filas y quitó 1»,
 *  sin las partes que valen cero. Null si no hay ninguna diferencia. */
export function veredicto(resumen: ResumenComparacion): string | null {
  const partes = [
    resumen.celdas_cambiadas > 0
      ? `cambió ${plural(resumen.celdas_cambiadas, "celda", "celdas")} en ${plural(resumen.filas_con_cambios, "fila", "filas")}`
      : "",
    resumen.anadidas > 0 ? `añadió ${plural(resumen.anadidas, "fila", "filas")}` : "",
    resumen.quitadas > 0 ? `quitó ${plural(resumen.quitadas, "fila", "filas")}` : "",
  ].filter(Boolean);
  if (!partes.length) return null;
  const ultima = partes.pop();
  return `El archivo nuevo ${partes.length ? `${partes.join(", ")} y ${ultima}` : ultima}`;
}

export default function PasoDiferencias({ estado, despachar, onEnMarcha }: Props) {
  const [lanzandoMarcado, setLanzandoMarcado] = useState(false);
  const [tareaMarcado, setTareaMarcado] = useState<string | null>(null);
  const [progresoMarcado, setProgresoMarcado] = useState<Progreso | null>(null);
  const marcando = lanzandoMarcado || tareaMarcado !== null;
  const [marcadoDescargado, setMarcadoDescargado] = useState(false);
  const vigente = useRef(true);
  useEffect(() => {
    vigente.current = true;
    return () => {
      vigente.current = false;
    };
  }, []);
  const { sesion, idTarea, resumen, vista, filtroColumna } = estado;

  // Sondeo de la copia marcada. Al terminar, de una forma u otra, se suelta.
  const terminarMarcado = () => {
    setTareaMarcado(null);
    setProgresoMarcado(null);
  };
  const sondeoMarcado = useSondeo({
    sesion,
    idTarea: tareaMarcado,
    activo: tareaMarcado !== null,
    consultar: apiComparacion.progresoMarcado,
    recoger: apiComparacion.resultadoMarcado,
    alProgresar: setProgresoMarcado,
    alCompletar: (salida) => {
      terminarMarcado();
      api.descargar(sesion!, salida);
      setMarcadoDescargado(true);
    },
    alFallar: (progreso) => {
      terminarMarcado();
      despachar({
        tipo: "error",
        valor: progreso.mensaje_error ?? "No se pudo marcar la versión nueva.",
      });
    },
    alPerder: (mensaje) => {
      terminarMarcado();
      despachar({ tipo: "error", valor: mensaje });
    },
    sinContacto: "Se perdió el contacto con la copia marcada.",
  });

  // El informe también se genera en segundo plano y se sigue su progreso.
  const informe = useGeneracion<"informe">({
    consultar: (sesionActual, generacion) =>
      apiComparacion.progresoInforme(sesionActual, idTarea!, generacion),
    recoger: (sesionActual, generacion) =>
      apiComparacion.resultadoInforme(sesionActual, idTarea!, generacion),
    alDescargar: () => despachar({ tipo: "descargado" }),
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el informe.",
    sinContacto: "Se perdió el contacto con la preparación del informe.",
  });
  const generandoInforme = informe.enMarcha;
  useAvisarEnMarcha(marcando || generandoInforme, onEnMarcha);

  const columnaFiltrada = vista === "cambios" ? filtroColumna : null;
  const partes = useVistaPorPartes<RespuestaVistaPrevia>(
    sesion && idTarea && resumen
      ? `${sesion}|${idTarea}|${vista}|${columnaFiltrada ?? ""}`
      : null,
    (desplazamiento, limite) =>
      apiComparacion.vistaPrevia(sesion!, idTarea!, {
        vista,
        columna: columnaFiltrada,
        limite,
        desplazamiento,
      }),
    (error) =>
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo preparar la vista previa.",
      }),
  );
  const previa = partes.datos;

  function descargarInforme() {
    despachar({ tipo: "error", valor: null });
    void informe.generar("informe", sesion!, (actual) =>
      apiComparacion.generarInforme(actual, idTarea!),
    );
  }

  /** La copia marcada tarda con libros grandes: se lanza y se sigue su progreso. */
  async function descargarMarcado() {
    setLanzandoMarcado(true);
    setMarcadoDescargado(false);
    despachar({ tipo: "error", valor: null });
    try {
      const { id_tarea: tarea } = await apiComparacion.lanzarMarcado(sesion!, idTarea!);
      if (vigente.current) setTareaMarcado(tarea);
    } catch (error) {
      despachar({
        tipo: "error",
        valor:
          error instanceof ErrorApi ? error.message : "No se pudo marcar la versión nueva.",
      });
    } finally {
      if (vigente.current) setLanzandoMarcado(false);
    }
  }

  if (!resumen) return null;
  const texto = veredicto(resumen);
  const filtros: { valor: typeof vista; etiqueta: string; cuenta: number }[] = [
    { valor: "cambios", etiqueta: "Cambios", cuenta: resumen.celdas_cambiadas },
    { valor: "anadidas", etiqueta: "Añadidas", cuenta: resumen.anadidas },
    { valor: "quitadas", etiqueta: "Quitadas", cuenta: resumen.quitadas },
  ];
  const nombreClave = estado.claveOriginal ?? "";

  return (
    <div className="flex flex-col gap-5">
      {/* El veredicto primero: qué tocó el área, en una frase. */}
      {texto ? (
        <Alerta tono="info" titulo={texto}>
          Comparadas {plural(resumen.columnas_comparadas, "columna", "columnas")} en{" "}
          {plural(resumen.emparejadas, "fila", "filas")} que están en las dos versiones.
        </Alerta>
      ) : (
        <Alerta
          tono="exito"
          titulo={`Las dos versiones son iguales en ${plural(resumen.columnas_comparadas, "la columna comparada", "las columnas comparadas")}`}
        >
          Ninguna fila se añadió ni se quitó, y ninguna celda cambió.
        </Alerta>
      )}

      {resumen.incidencias.map((incidencia) => (
        <Alerta key={`${incidencia.tipo}-${incidencia.origen}`} tono="aviso">
          En la {incidencia.origen},{" "}
          {incidencia.tipo === "CLAVE_VACIA"
            ? plural(incidencia.cantidad, "fila no tiene clave", "filas no tienen clave")
            : incidencia.tipo === "CLAVE_REPETIDA_EN_LA_OTRA"
              ? plural(
                  incidencia.cantidad,
                  "fila tiene una clave que está repetida en la otra versión",
                  "filas tienen una clave que está repetida en la otra versión",
                )
              : plural(incidencia.cantidad, "clave está repetida", "claves están repetidas")}
          :{" "}
          {incidencia.tipo === "CLAVE_REPETIDA_EN_LA_OTRA" && incidencia.cantidad === 1
            ? "no se comparó porque no se sabe con cuál emparejarla. Está"
            : "sus filas no se compararon porque no se sabe con cuál emparejarlas. Están"}{" "}
          en la hoja «Incidencias» del informe.
        </Alerta>
      ))}

      {/* Cifras sueltas: no se suman entre sí. */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Cifra etiqueta="Filas emparejadas" valor={numero(resumen.emparejadas)} />
        <Cifra etiqueta="Añadidas" valor={numero(resumen.anadidas)} />
        <Cifra etiqueta="Quitadas" valor={numero(resumen.quitadas)} />
        <Cifra etiqueta="Celdas cambiadas" valor={numero(resumen.celdas_cambiadas)} />
      </div>
      <p className="pie -mt-2">
        {plural(resumen.rellenos, "rellenada", "rellenadas")} ·{" "}
        {plural(resumen.borrados, "borrada", "borradas")} ·{" "}
        {plural(resumen.modificados, "modificada", "modificadas")} · en{" "}
        {duracion(resumen.segundos_total)}
        {resumen.solo_nueva.length > 0 && ` · columnas nuevas: ${resumen.solo_nueva.join(", ")}`}
        {resumen.solo_original.length > 0 &&
          ` · columnas que ya no están: ${resumen.solo_original.join(", ")}`}
      </p>

      {resumen.cambios_por_columna.length > 0 && (
        <Tarjeta titulo="Qué columnas cambiaron" descripcion="Dé clic en una para ver sólo sus cambios.">
          <div className="flex flex-wrap gap-2">
            <BotonColumna
              elegido={vista === "cambios" && filtroColumna === null}
              onClick={() => despachar({ tipo: "vista", valor: "cambios", columna: null })}
            >
              Todas · {numero(resumen.celdas_cambiadas)}
            </BotonColumna>
            {resumen.cambios_por_columna.map(({ columna, cantidad }) => (
              <BotonColumna
                key={columna}
                elegido={vista === "cambios" && filtroColumna === columna}
                onClick={() => despachar({ tipo: "vista", valor: "cambios", columna })}
              >
                {columna} · {numero(cantidad)}
              </BotonColumna>
            ))}
          </div>
        </Tarjeta>
      )}

      {texto && (
        <Tarjeta
          titulo="Vista previa"
          descripcion={
            previa
              ? vista === "cambios" && filtroColumna
                ? `${plural(previa.total, "cambio", "cambios")} en ${filtroColumna}`
                : `${plural(previa.total, "fila", "filas")}`
              : "Preparando…"
          }
          accion={
            <ControlSegmentado
              etiqueta="Qué ver"
              opciones={filtros}
              valor={vista}
              onCambio={(valor) => despachar({ tipo: "vista", valor })}
            />
          }
        >
          <TablaVistaPrevia
            columnas={previa?.columnas ?? []}
            filas={previa?.filas ?? []}
            cambios={vista === "cambios"}
            vacio={
              vista === "cambios"
                ? "Ninguna celda cambió."
                : vista === "anadidas"
                  ? "No se añadió ninguna fila."
                  : "No se quitó ninguna fila."
            }
          />
          {previa && previa.total > previa.filas.length && (
            <div className="mt-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <p className="pie">
                Se muestran {numero(previa.filas.length)} de {numero(previa.total)}. El informe
                los incluye todos.
              </p>
              <Boton
                tono="sutil"
                tamano="compacto"
                onClick={partes.verMas}
                disabled={!partes.puedeVerMas}
                className="shrink-0 disabled:hidden"
              >
                Ver más
              </Boton>
            </div>
          )}
        </Tarjeta>
      )}

      <Tarjeta
        titulo="Descargas"
        descripcion="Se generan en el momento y se borran del servidor al entregarlas."
      >
        <ul className="flex flex-col gap-2 text-sm">
          <li>
            <strong className="font-semibold">Informe de diferencias</strong>: un Excel con el
            resumen, los cambios celda a celda, las filas añadidas, las quitadas y las
            incidencias.
          </li>
          <li>
            <strong className="font-semibold">Versión nueva marcada</strong>: el archivo nuevo con
            las celdas cambiadas en amarillo (con su valor anterior en un comentario) y las filas
            añadidas en verde.
          </li>
        </ul>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Boton
            tono="secundario"
            onClick={descargarMarcado}
            cargando={marcando}
            disabled={!resumen.admite_marcado || marcando || generandoInforme}
            icono={<Paintbrush size={15} />}
          >
            Descargar la versión nueva marcada
          </Boton>
        </div>
        {!resumen.admite_marcado && (
          <p className="pie mt-2">
            La versión nueva no es un libro de Excel (.xlsx): sólo se puede marcar un libro de
            Excel. El informe sí está disponible.
          </p>
        )}
        {sondeoMarcado.aviso && (
          <div className="mt-3">
            <AvisoSinRespuesta
              aviso={sondeoMarcado.aviso}
              onDejarDeEsperar={sondeoMarcado.dejarDeEsperar}
            />
          </div>
        )}
        {tareaMarcado !== null && progresoMarcado !== null && (
          <div className="mt-3">
            <BarraProgreso progreso={progresoMarcado} />
          </div>
        )}
        <EsperaGeneracion generacion={informe} />
        <div className="mt-4 flex flex-wrap items-center gap-x-3 border-t border-borde pt-4">
          <p className="pie mr-auto">¿Lo repetirá con otros archivos?</p>
          <GuardarConfiguracion
            nombreSugerido={`Comparar por ${nombreClave}`}
            construir={(nombre) => ({
              formato: "crucefuzzy-configuracion",
              version: 1,
              tarea: "comparar",
              nombre,
              guardada: hoy(),
              comparar: {
                columna_clave_original: estado.claveOriginal ?? "",
                columna_clave_nueva: estado.claveNueva ?? "",
                opciones_clave: estado.opcionesClave,
                columnas_excluidas: estado.excluidas,
              },
            })}
          />
        </div>
      </Tarjeta>

      <p className="pie text-center text-balance">
        Comparar no escribe nada. ¿Quiere aplicar estos cambios a su base? Use «Consolidar un
        archivo base».
      </p>

      {/* Siempre en el DOM, para que el lector de pantalla anuncie la descarga. */}
      <p role="status" className="pie text-center text-balance empty:hidden">
        {(estado.descargado || marcadoDescargado) && !marcando && !generandoInforme
          ? "Archivo descargado. Búsquelo en su carpeta de Descargas."
          : null}
      </p>

      <AccionPrincipal>
        <Boton
          onClick={descargarInforme}
          cargando={generandoInforme}
          disabled={generandoInforme || marcando}
          icono={<Download size={15} />}
        >
          Descargar el informe
        </Boton>
      </AccionPrincipal>
    </div>
  );
}

function BotonColumna({
  elegido,
  onClick,
  children,
}: {
  elegido: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={elegido}
      onClick={onClick}
      className={`pulsable min-h-9 rounded-full px-3 py-1 text-nota font-medium ${
        elegido
          ? "bg-acento-suave text-acento-oscuro inset-ring-2 inset-ring-acento"
          : "bg-relleno/60 text-tinta hover:bg-relleno"
      }`}
    >
      {children}
    </button>
  );
}
