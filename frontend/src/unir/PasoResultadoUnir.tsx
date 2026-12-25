import { Download } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import ControlSegmentado from "../componentes/ControlSegmentado";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import { AccionPrincipal } from "../componentes/Pantalla";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha, useSondeo } from "../componentes/useSondeo";
import { useVistaPorPartes } from "../componentes/useVistaPorPartes";
import type { Accion, EstadoUnir } from "../estado/unir";
import { ErrorApi, api, apiUnion } from "../servicios/api";
import { numero, plural } from "../servicios/formato";
import type { Progreso, RespuestaVistaPrevia } from "../tipos/api";

interface Props {
  estado: EstadoUnir;
  despachar: (accion: Accion) => void;
  /** Avisa de si la descarga está en marcha (sobre todo la copia con formato,
   *  que va en segundo plano), para que el asistente bloquee la barra de pasos. */
  onEnMarcha?: (enMarcha: boolean) => void;
}


export default function PasoResultadoUnir({ estado, despachar, onEnMarcha }: Props) {
  const [generando, setGenerando] = useState(false);
  const [tareaFormato, setTareaFormato] = useState<string | null>(null);
  const [progresoFormato, setProgresoFormato] = useState<Progreso | null>(null);
  const vigente = useRef(true);
  useEffect(() => {
    vigente.current = true;
    return () => {
      vigente.current = false;
    };
  }, []);
  const { sesion, idTarea, resumen } = estado;

  const vista = useVistaPorPartes<RespuestaVistaPrevia>(
    sesion && idTarea && resumen ? `${sesion}|${idTarea}` : null,
    (desplazamiento, limite) =>
      apiUnion.vistaPrevia(sesion!, idTarea!, { limite, desplazamiento }),
    (error) =>
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo preparar la vista previa.",
      }),
  );
  const previa = vista.datos;

  // Con formato tarda (openpyxl): se lanza y se sigue su progreso. Al
  // terminar, de una forma u otra, se suelta.
  const terminarFormato = () => {
    setTareaFormato(null);
    setProgresoFormato(null);
  };
  const sondeoFormato = useSondeo({
    sesion,
    idTarea: tareaFormato,
    activo: tareaFormato !== null,
    consultar: apiUnion.progresoFormato,
    recoger: apiUnion.resultadoFormato,
    alProgresar: setProgresoFormato,
    alCompletar: (salida) => {
      terminarFormato();
      api.descargar(sesion!, salida);
      despachar({ tipo: "descargado" });
    },
    alFallar: (progreso) => {
      terminarFormato();
      despachar({
        tipo: "error",
        valor: progreso.mensaje_error ?? "No se pudo unir conservando el formato.",
      });
    },
    alPerder: (mensaje) => {
      terminarFormato();
      despachar({ tipo: "error", valor: mensaje });
    },
    sinContacto: "Se perdió el contacto con la copia con formato.",
  });
  // Sólo los datos (.xlsx o .csv): también se generan en segundo plano.
  const generacion = useGeneracion<"datos">({
    consultar: (sesionActual, generacionActual) =>
      apiUnion.progresoSalida(sesionActual, idTarea!, generacionActual),
    recoger: (sesionActual, generacionActual) =>
      apiUnion.resultadoSalida(sesionActual, idTarea!, generacionActual),
    alDescargar: () => despachar({ tipo: "descargado" }),
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el archivo.",
    sinContacto: "Se perdió el contacto con la preparación del archivo.",
  });
  const ocupado = generando || tareaFormato !== null || generacion.enMarcha;
  useAvisarEnMarcha(ocupado, onEnMarcha);

  async function descargar() {
    despachar({ tipo: "error", valor: null });
    if (estado.formato !== "formato") {
      const formato = estado.formato;
      await generacion.generar("datos", sesion!, (actual) =>
        apiUnion.generarSalida(actual, idTarea!, formato),
      );
      return;
    }
    setGenerando(true);
    try {
      const { id_tarea: tarea } = await apiUnion.lanzarFormato(sesion!, idTarea!);
      if (vigente.current) setTareaFormato(tarea);
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo generar el archivo.",
      });
    } finally {
      if (vigente.current) {
        setGenerando(false);
      }
    }
  }

  if (!resumen) return null;
  const avisos = [
    ...resumen.faltan.map(
      (f) => `${f.columna} falta en ${f.faltan_en.join(", ")}: sus celdas quedan vacías.`,
    ),
    ...resumen.convertidas.map(
      (c) =>
        `${c.columna} se unió como texto (${c.motivo}). ` +
        // El motivo del servidor termina así cuando lo que no casa son fechas.
        (c.motivo.endsWith(" es fecha")
          ? "Las fechas pueden quedar escritas de formas distintas y Excel no las ordenará como fechas."
          : "Excel la tratará como texto: no la sumará ni la ordenará como número o fecha."),
    ),
    ...resumen.chocan.map(
      (c) => `En ${c.archivo}, ${c.columnas.join(" y ")} se unieron como columnas distintas.`,
    ),
  ];

  return (
    <div className="flex flex-col gap-5">
      <Alerta
        tono="exito"
        titulo={`Se unieron ${plural(resumen.archivos.length, "archivo", "archivos")} en uno de ${plural(resumen.filas, "fila", "filas")} y ${plural(resumen.columnas, "columna", "columnas")}`}
      >
        Revise abajo cuántas filas aportó cada uno.
      </Alerta>

      {avisos.length > 3 ? (
        <Alerta tono="aviso" titulo={`${avisos.length} avisos sobre las columnas`}>
          <ul className="mt-1 list-disc pl-5">
            {avisos.map((aviso) => (
              <li key={aviso}>{aviso}</li>
            ))}
          </ul>
        </Alerta>
      ) : (
        avisos.map((aviso) => (
          <Alerta key={aviso} tono="aviso">
            {aviso}
          </Alerta>
        ))
      )}

      <Tarjeta titulo="Filas de cada archivo">
        <ol className="flex flex-col divide-y divide-borde text-sm">
          {resumen.archivos.map((archivo, indice) => (
            <li key={`${archivo.nombre}-${indice}`} className="flex items-baseline justify-between gap-4 py-2">
              <span className="line-clamp-2 min-w-0 break-all" title={archivo.nombre}>
                <span className="cifra mr-2 text-tenue">{indice + 1}.</span>
                {archivo.nombre}
              </span>
              <span className={`cifra shrink-0 ${archivo.filas === 0 ? "font-medium text-alerta" : "text-tenue"}`}>
                {archivo.filas === 0 ? "vacío" : plural(archivo.filas, "fila", "filas")}
              </span>
            </li>
          ))}
        </ol>
      </Tarjeta>

      <Tarjeta
        titulo="Vista previa"
        descripcion={previa ? `${numero(previa.total)} filas` : "Preparando…"}
      >
        <TablaVistaPrevia columnas={previa?.columnas ?? []} filas={previa?.filas ?? []} />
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

      <Tarjeta
        titulo="Descargar el archivo unido"
        descripcion="Se genera en el momento y se borra del servidor al entregarlo."
      >
        <ControlSegmentado
          etiqueta="Cómo descargarlo"
          rotulo="Formato"
          opciones={[
            {
              valor: "formato",
              etiqueta: "Excel con el formato del primero",
              desactivada: !resumen.admite_formato,
            },
            { valor: "xlsx", etiqueta: "Excel, sólo datos" },
            { valor: "csv", etiqueta: "CSV" },
          ]}
          valor={estado.formato}
          onCambio={(valor) => despachar({ tipo: "formato", valor })}
          desactivado={ocupado}
        />
        <p className="pie mt-3">
          {!resumen.admite_formato
            ? "Para conservar el formato, el primer archivo tiene que ser un libro de Excel (.xlsx): vuelva al paso 1 y póngalo primero."
            : estado.formato === "formato"
              ? "Una copia del primer libro con las filas de los demás debajo, con su mismo formato y sus listas desplegables. Las fórmulas del primer archivo no se copian a las filas nuevas: llevan los valores tal como venían."
              : "Sólo los datos, con los encabezados en negrita."}
        </p>
        {sondeoFormato.aviso && (
          <div className="mt-3">
            <AvisoSinRespuesta
              aviso={sondeoFormato.aviso}
              onDejarDeEsperar={sondeoFormato.dejarDeEsperar}
            />
          </div>
        )}
        {tareaFormato !== null && progresoFormato && (
          <div className="mt-3">
            <BarraProgreso progreso={progresoFormato} />
          </div>
        )}
        <EsperaGeneracion generacion={generacion} />
      </Tarjeta>

      <p className="pie text-center text-balance">
        ¿Puede haber filas repetidas entre archivos? Use «Encontrar duplicados» con el archivo
        unido.
      </p>

      {/* Siempre en el DOM, para que el lector de pantalla anuncie la descarga. */}
      <p role="status" className="pie text-center text-balance empty:hidden">
        {estado.descargado && !ocupado
          ? "Archivo descargado. Búsquelo en su carpeta de Descargas."
          : null}
      </p>

      <AccionPrincipal>
        <Boton
          onClick={descargar}
          cargando={ocupado}
          disabled={ocupado}
          icono={<Download size={15} />}
        >
          Descargar
        </Boton>
      </AccionPrincipal>
    </div>
  );
}
