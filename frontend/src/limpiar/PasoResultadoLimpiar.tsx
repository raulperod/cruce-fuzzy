import { Download, RotateCw, Sparkles, Table } from "lucide-react";
import { useEffect, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import { AccionPrincipal } from "../componentes/Pantalla";
import Tarjeta from "../componentes/Tarjeta";
import { useSondeo } from "../componentes/useSondeo";
import {
  type Accion,
  type EstadoLimpiar,
  construirConfiguracion,
  enMarcha,
  nombreConfiguracion,
  peticion,
  previaVigente,
} from "../estado/limpiar";
import { ErrorApi, api, apiLimpieza } from "../servicios/api";
import type { SolicitudLimpieza } from "../tipos/limpieza";
import { bytes, numero, plural } from "../servicios/formato";

interface Props {
  estado: EstadoLimpiar;
  despachar: (accion: Accion) => void;
}

const MAYUSCULAS_LEGIBLE = {
  sin_cambio: null,
  mayusculas: "MAYÚSCULAS",
  minusculas: "minúsculas",
  titulo: "Tipo Título",
} as const;

export default function PasoResultadoLimpiar({ estado, despachar }: Props) {
  const [lanzando, setLanzando] = useState(false);
  const [cancelando, setCancelando] = useState(false);
  const [descargando, setDescargando] = useState(false);
  // El servidor rechazó la copia con formato por demasiadas celdas: su mensaje, y
  // junto a él se ofrece descargar sólo los datos.
  const [demasiadasCeldas, setDemasiadasCeldas] = useState<string | null>(null);

  // La misma regla que la barra de pasos del asistente.
  const corriendo = enMarcha(estado);

  // Sondeo del progreso mientras se escribe el archivo limpio. Si la tarea o
  // la sesión ya no existen, o el archivo limpio ya no se puede recoger, no
  // hay nada que esperar: se suelta y deja de bloquear los pasos.
  const sondeo = useSondeo({
    sesion: estado.sesion,
    idTarea: estado.idTarea,
    activo: corriendo,
    consultar: apiLimpieza.progreso,
    recoger: apiLimpieza.resultado,
    alProgresar: (progreso) => despachar({ tipo: "progreso", valor: progreso }),
    alCompletar: (resultado) => despachar({ tipo: "resultado", valor: resultado }),
    alCancelar: () => despachar({ tipo: "cancelado" }),
    alFallar: (progreso) =>
      despachar({
        tipo: "error",
        valor: progreso.mensaje_error ?? "La limpieza terminó con un error.",
      }),
    alPerder: (mensaje) => despachar({ tipo: "resultadoPerdido", mensaje }),
    sinContacto: "Se perdió el contacto con la limpieza.",
  });

  // Cualquier cambio de tarea (otra lanzada, cancelada, soltada) deja «Cancelar»
  // disponible: si la anterior terminó justo al darle clic, no se arrastra.
  useEffect(() => {
    setCancelando(false);
  }, [estado.idTarea]);

  async function lanzar(formato: NonNullable<SolicitudLimpieza["formato"]> = "copia") {
    setLanzando(true);
    setDemasiadasCeldas(null);
    despachar({ tipo: "error", valor: null });
    try {
      const respuesta = await apiLimpieza.lanzar(estado.sesion!, {
        columnas: peticion(estado),
        formato,
      });
      despachar({ tipo: "lanzado", idTarea: respuesta.id_tarea });
    } catch (error) {
      if (error instanceof ErrorApi && error.codigo === "DEMASIADAS_CELDAS") {
        setDemasiadasCeldas(error.message);
        return;
      }
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo lanzar la limpieza.",
      });
    } finally {
      setLanzando(false);
    }
  }

  async function cancelar() {
    setCancelando(true);
    try {
      await apiLimpieza.cancelar(estado.sesion!, estado.idTarea!);
      // El sondeo verá la tarea cancelada y devolverá la pantalla de antes.
    } catch (error) {
      setCancelando(false);
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cancelar la limpieza.",
      });
    }
  }

  /** Se vuelve a pedir el resultado antes de descargar: así, si el archivo
   *  subido cambió o el limpio ya no está, se dice en vez de dar un enlace roto. */
  async function descargar() {
    setDescargando(true);
    despachar({ tipo: "error", valor: null });
    try {
      const salida = await apiLimpieza.resultado(estado.sesion!, estado.idTarea!);
      api.descargar(estado.sesion!, salida);
      despachar({ tipo: "descargado" });
    } catch (error) {
      const perdido =
        error instanceof ErrorApi &&
        (error.codigo === "RECURSO_NO_ENCONTRADO" || error.codigo === "RESULTADO_CADUCADO");
      if (perdido) {
        despachar({ tipo: "resultadoPerdido", mensaje: error.message });
      } else {
        despachar({
          tipo: "error",
          valor: error instanceof ErrorApi ? error.message : "No se pudo descargar el archivo.",
        });
      }
    } finally {
      setDescargando(false);
    }
  }

  if (corriendo) {
    const celdas = (estado.progreso?.totales ?? 0) > 1;
    return (
      <div className="flex flex-col gap-4">
        {sondeo.aviso && (
          <AvisoSinRespuesta aviso={sondeo.aviso} onDejarDeEsperar={sondeo.dejarDeEsperar} />
        )}
        <BarraProgreso
          progreso={estado.progreso}
          etiquetaProcesadas={celdas ? "Celdas revisadas" : "Pasos"}
        />
        <p className="pie text-center">
          Puede dejar esta pantalla abierta; el archivo limpio se está escribiendo en el servidor.
        </p>
        <AccionPrincipal>
          <Boton tono="secundario" onClick={cancelar} cargando={cancelando}>
            Cancelar la limpieza
          </Boton>
        </AccionPrincipal>
      </div>
    );
  }

  const previa = previaVigente(estado) ? estado.previa : null;
  const columnasConCambios = previa?.columnas.filter((c) => c.cambian > 0) ?? [];
  const opciones = new Map(estado.elegidas.map((c) => [c.nombre, c]));
  const resultado = estado.resultado;
  // «Generar de nuevo» repite lo que se generó: si fue «sólo los datos» (porque la
  // copia con formato no cabía), otra vez sólo los datos, y no la copia que se rechazó.
  // Se sabe por el nombre que le pone el servidor, así que vale también tras recargar.
  const formatoDeNuevo = resultado?.nombre_archivo.endsWith("_limpio_datos.xlsx")
    ? "datos"
    : "copia";

  return (
    <div className="flex flex-col gap-5">
      {resultado ? (
        <>
          <div className="desplegar">
            <Alerta tono="exito" titulo="El archivo limpio está listo">
              {resultado.nombre_archivo} · {bytes(resultado.bytes)} ·{" "}
              {plural(resultado.escritas, "celda cambiada", "celdas cambiadas")}
            </Alerta>
          </div>
          {resultado.con_formula > 0 && (
            <Alerta tono="aviso">
              {resultado.con_formula === 1
                ? "De las celdas previstas, 1 tiene una fórmula: se dejó como estaba, para no borrarla."
                : `De las celdas previstas, ${numero(resultado.con_formula)} tienen fórmula: se dejaron como estaban, para no borrarlas.`}
            </Alerta>
          )}
          {resultado.no_coinciden > 0 && (
            <Alerta tono="aviso">
              {resultado.no_coinciden === 1
                ? "1 celda no se cambió porque en el archivo no coincidía con lo leído."
                : `${numero(resultado.no_coinciden)} celdas no se cambiaron porque en el archivo no coincidían con lo leído.`}
            </Alerta>
          )}
          {estado.descargado && (
            <p className="pie text-center text-balance">
              Ya lo descargó. El archivo se borró del servidor al entregarlo: si lo necesita otra
              vez, vuelva a generarlo.
            </p>
          )}
        </>
      ) : (
        previa && (
          <Alerta tono="info" titulo={`Se cambiarán ${plural(previa.total_cambian, "celda", "celdas")} en ${plural(columnasConCambios.length, "columna", "columnas")}`}>
            El archivo que subió no se toca: se descarga una copia con esas celdas corregidas
            {estado.saleSinFormato
              ? ", como .xlsx sin colores ni listas."
              : demasiadasCeldas
                ? ". Con su formato no cabe: vea el aviso de abajo."
                : " y todo lo demás igual."}
          </Alerta>
        )
      )}

      {demasiadasCeldas && !resultado && (
        <Alerta tono="aviso" titulo="El archivo es demasiado grande para conservar su formato">
          <p>{demasiadasCeldas}</p>
          <div className="mt-3">
            <Boton
              tono="secundario"
              onClick={() => lanzar("datos")}
              cargando={lanzando}
              icono={<Table size={15} />}
            >
              Descargar sólo los datos
            </Boton>
          </div>
        </Alerta>
      )}

      {estado.progreso?.estado === "error" && (
        <Alerta tono="error" titulo="El archivo limpio no se generó">
          {estado.progreso.mensaje_error}
        </Alerta>
      )}

      {previa && (
        <Tarjeta titulo={resultado ? "Lo previsto por columna" : "Qué se limpia"}>
          <ul className="flex flex-col divide-y divide-borde text-sm">
            {previa.columnas.map((columna) => {
              const elegida = opciones.get(columna.nombre);
              const que = elegida
                ? [
                    elegida.espacios && "espacios de más",
                    elegida.quitar_acentos &&
                      (elegida.conservar_enie ? "acentos (sin tocar la Ñ)" : "acentos y Ñ"),
                    MAYUSCULAS_LEGIBLE[elegida.mayusculas],
                  ].filter(Boolean)
                : [];
              return (
                <li
                  key={columna.nombre}
                  className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2"
                >
                  <span className="min-w-0">
                    <span className="font-medium">{columna.nombre}</span>
                    <span className="pie block">{que.join(" · ")}</span>
                  </span>
                  <span
                    className={`cifra shrink-0 ${columna.cambian === 0 ? "text-tenue" : "font-medium"}`}
                  >
                    {columna.cambian === 0
                      ? "No cambia nada"
                      : plural(columna.cambian, "celda", "celdas")}
                  </span>
                </li>
              );
            })}
          </ul>
          <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-borde pt-4">
            <p className="pie mr-auto">¿Lo repetirá con otros archivos?</p>
            <GuardarConfiguracion
              nombreSugerido={nombreConfiguracion(estado)}
              construir={(nombre) => construirConfiguracion(estado, nombre)}
            />
          </div>
        </Tarjeta>
      )}

      {!previa && !resultado && (
        <Alerta tono="aviso">
          Falta calcular qué cambiaría: vuelva al paso anterior y revise las columnas.
        </Alerta>
      )}

      <AccionPrincipal>
        {resultado && !estado.descargado ? (
          <Boton onClick={descargar} cargando={descargando} icono={<Download size={15} />}>
            Descargar el archivo limpio
          </Boton>
        ) : (
          <Boton
            onClick={() => lanzar(resultado ? formatoDeNuevo : "copia")}
            cargando={lanzando}
            disabled={!previa || previa.total_cambian === 0}
            icono={
              resultado || estado.progreso?.estado === "error" ? (
                <RotateCw size={15} />
              ) : (
                <Sparkles size={15} />
              )
            }
          >
            {resultado ? "Generar de nuevo" : "Generar archivo limpio"}
          </Boton>
        )}
      </AccionPrincipal>
    </div>
  );
}
