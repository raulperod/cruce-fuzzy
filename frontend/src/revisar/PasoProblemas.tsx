import { Download } from "lucide-react";
import { useId } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import Etiqueta from "../componentes/Etiqueta";
import { AccionPrincipal } from "../componentes/Pantalla";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import { useVistaPorPartes } from "../componentes/useVistaPorPartes";
import {
  type Accion,
  type EstadoRevisar,
  construirConfiguracion,
  nombreConfiguracion,
  salidaDe,
} from "../estado/revisar";
import { ErrorApi, apiRevision } from "../servicios/api";
import { numero, plural } from "../servicios/formato";
import type { Nivel, Problema, RespuestaProblemas, ResumenRevision } from "../tipos/revision";

interface Props {
  estado: EstadoRevisar;
  despachar: (accion: Accion) => void;
  /** Avisa de si se está preparando la descarga, para que el asistente
   *  bloquee la barra de pasos mientras tanto (salir la dejaría huérfana). */
  onEnMarcha?: (enMarcha: boolean) => void;
}

const SELECTOR =
  "w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm font-medium";

/** «312 errores y 40 por confirmar en 298 de 10 000 filas». */
export function veredicto(resumen: ResumenRevision): string {
  const partes = [
    resumen.errores > 0 && plural(resumen.errores, "error", "errores"),
    resumen.por_confirmar > 0 && `${numero(resumen.por_confirmar)} por confirmar`,
  ].filter(Boolean);
  return `${partes.join(" y ")} en ${numero(resumen.filas_con_problema)} de ${plural(resumen.filas, "fila", "filas")}`;
}

export default function PasoProblemas({ estado, despachar, onEnMarcha }: Props) {
  const { sesion, idTarea, resumen, filtro } = estado;
  const idColumna = useId();
  const idMotivo = useId();
  const salida = salidaDe(estado);

  const generacion = useGeneracion<"descarga">({
    consultar: (sesionActual, generacionActual) =>
      apiRevision.progresoSalida(sesionActual, idTarea!, generacionActual),
    recoger: (sesionActual, generacionActual) =>
      apiRevision.resultadoSalida(sesionActual, idTarea!, generacionActual),
    alDescargar: () => despachar({ tipo: "descargado" }),
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el archivo.",
    sinContacto: "Se perdió el contacto con la preparación del archivo.",
  });
  const generando = generacion.enMarcha;
  useAvisarEnMarcha(generando, onEnMarcha);

  const total = resumen ? resumen.errores + resumen.por_confirmar : 0;
  const vista = useVistaPorPartes<RespuestaProblemas>(
    sesion && idTarea && total > 0 ? JSON.stringify([sesion, idTarea, filtro]) : null,
    (desplazamiento, limite) =>
      apiRevision.problemas(sesion!, idTarea!, { ...filtro, limite, desplazamiento }),
    (error) =>
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo preparar la lista.",
      }),
    { maximo: 1000 },
  );
  const lista = vista.datos;

  function descargar() {
    despachar({ tipo: "error", valor: null });
    void generacion.generar("descarga", sesion!, (actual) =>
      apiRevision.generarSalida(actual, idTarea!, salida),
    );
  }

  if (!resumen) return null;

  const guardar = (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <p className="pie mr-auto">¿Lo repetirá con otros archivos?</p>
      <GuardarConfiguracion
        nombreSugerido={nombreConfiguracion(estado)}
        construir={(nombre) => construirConfiguracion(estado, nombre)}
      />
    </div>
  );
  const avisos = resumen.avisos.map((aviso) => (
    <Alerta key={aviso} tono="aviso">
      {aviso}
    </Alerta>
  ));

  if (total === 0) {
    return (
      <div className="flex flex-col gap-5">
        <Alerta
          tono="exito"
          titulo={`No se encontró ningún problema en ${plural(resumen.filas, "fila", "filas")}`}
        >
          Se comprobó cómo están escritos los datos y que cuadren entre sí, no que existan. No hay
          nada que descargar.
        </Alerta>
        {avisos}
        {guardar}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      {/* El veredicto primero: cuánto hay que corregir. */}
      <Alerta tono={resumen.errores > 0 ? "error" : "aviso"} titulo={veredicto(resumen)}>
        {resumen.errores > 0 &&
          "Un error es un dato que no puede ser correcto tal y como está. "}
        {resumen.por_confirmar > 0 &&
          "«Por confirmar» es algo raro que a veces está bien: compruébelo con la persona o su documento."}
      </Alerta>
      {avisos}

      <Tarjeta titulo="Por columna">
        <ul className="-my-2 divide-y divide-borde text-sm">
          {resumen.columnas.map((columna) => (
            <li
              key={columna.nombre}
              className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2"
            >
              <span className="min-w-0 truncate font-medium" title={columna.nombre}>
                {columna.nombre}
              </span>
              <span className="cifra shrink-0">
                {columna.errores + columna.por_confirmar === 0 ? (
                  <span className="text-tenue">Sin problemas</span>
                ) : (
                  [
                    columna.errores > 0 && plural(columna.errores, "error", "errores"),
                    columna.por_confirmar > 0 && `${numero(columna.por_confirmar)} por confirmar`,
                  ]
                    .filter(Boolean)
                    .join(" · ")
                )}
              </span>
            </li>
          ))}
        </ul>
      </Tarjeta>

      <Tarjeta
        titulo="Lista de problemas"
        descripcion={
          lista ? plural(lista.total, "problema", "problemas") : "Preparando…"
        }
        accion={
          <ControlSegmentado<Nivel | "todos">
            etiqueta="Qué problemas ver"
            opciones={[
              { valor: "todos", etiqueta: "Todos", cuenta: total },
              { valor: "error", etiqueta: "Errores", cuenta: resumen.errores },
              { valor: "confirmar", etiqueta: "Por confirmar", cuenta: resumen.por_confirmar },
            ]}
            valor={filtro.nivel ?? "todos"}
            onCambio={(valor) =>
              despachar({ tipo: "filtro", cambio: { nivel: valor === "todos" ? null : valor } })
            }
          />
        }
      >
        <div className="mb-3 grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor={idColumna} className="pie block">
              Columna
            </label>
            <select
              id={idColumna}
              value={filtro.columna ?? ""}
              onChange={(evento) =>
                despachar({ tipo: "filtro", cambio: { columna: evento.target.value || null } })
              }
              className={`mt-1 ${SELECTOR}`}
            >
              <option value="">Todas</option>
              {resumen.columnas.map(({ nombre }) => (
                <option key={nombre} value={nombre}>
                  {nombre}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor={idMotivo} className="pie block">
              Motivo
            </label>
            <select
              id={idMotivo}
              value={filtro.motivo ?? ""}
              onChange={(evento) =>
                despachar({ tipo: "filtro", cambio: { motivo: evento.target.value || null } })
              }
              className={`mt-1 ${SELECTOR}`}
            >
              <option value="">Todos</option>
              {resumen.motivos.map(({ motivo, texto, cuantos }) => (
                <option key={motivo} value={motivo}>
                  {texto} ({numero(cuantos)})
                </option>
              ))}
            </select>
          </div>
        </div>

        {lista && lista.filas.length === 0 && (
          <p className="py-4 text-center text-sm text-tenue">
            No hay problemas con estos filtros.
          </p>
        )}
        <ul
          aria-busy={!vista.alDia}
          className={`divide-y divide-borde transition-opacity ${vista.alDia ? "" : "opacity-50"}`}
        >
          {lista?.filas.map((problema) => (
            <FilaProblema
              key={`${problema.fila}-${problema.columna}-${problema.motivo}-${problema.otra_columna}`}
              problema={problema}
            />
          ))}
        </ul>
        {lista && lista.total > lista.filas.length && (
          <div className="mt-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <p className="pie">
              Se muestran los primeros {numero(lista.filas.length)} de {numero(lista.total)}. El
              archivo descargado lleva los demás.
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

      <Tarjeta
        titulo="Descargar el resultado"
        descripcion={
          salida === "copia"
            ? "Su libro tal cual, con los errores en rojo y lo que hay que confirmar en amarillo, y dos hojas más: la lista de problemas y el resumen."
            : "Un Excel con la lista de problemas (fila, columna, valor y motivo) y el resumen."
        }
      >
        <ControlSegmentado
          etiqueta="Qué descargar"
          opciones={[
            {
              valor: "copia",
              etiqueta: "Copia en color",
              desactivada: !estado.propuestas?.copia,
            },
            { valor: "lista", etiqueta: "Sólo la lista" },
          ]}
          valor={salida}
          onCambio={(valor) => despachar({ tipo: "salida", valor })}
          desactivado={generando}
        />
        <p className="pie mt-3">
          {!estado.propuestas?.copia && `${estado.propuestas?.motivo_sin_copia ?? ""} `}
          Cada descarga se genera en el momento y el archivo se borra del servidor al entregarlo.
        </p>
        <EsperaGeneracion generacion={generacion} />
        <div className="mt-4 border-t border-borde pt-4">{guardar}</div>
      </Tarjeta>

      <AccionPrincipal>
        <Boton
          onClick={descargar}
          cargando={generando}
          disabled={generando}
          icono={<Download size={15} />}
        >
          {salida === "copia" ? "Descargar la copia" : "Descargar la lista"}
        </Boton>
      </AccionPrincipal>
    </div>
  );
}

function FilaProblema({ problema }: { problema: Problema }) {
  return (
    <li className="grid gap-x-4 gap-y-1 py-2.5 text-sm sm:grid-cols-[7rem_minmax(0,1fr)_minmax(0,1.6fr)]">
      <span className="flex items-center gap-2 sm:flex-col sm:items-start sm:gap-1">
        <span className="cifra font-medium">Fila {numero(problema.fila)}</span>
        <Etiqueta tono={problema.nivel === "error" ? "fallo" : "alerta"}>
          {problema.nivel === "error" ? "Error" : "Por confirmar"}
        </Etiqueta>
      </span>
      <span className="min-w-0">
        <span className="pie block truncate" title={problema.columna}>
          {problema.columna}
        </span>
        {problema.valor === null ? (
          <span className="text-tenue italic">(sin dato)</span>
        ) : (
          <span className="block break-words whitespace-pre-wrap">{problema.valor}</span>
        )}
      </span>
      <span className="min-w-0 break-words text-tenue sm:self-center">{problema.texto}</span>
    </li>
  );
}
