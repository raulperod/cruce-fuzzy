import { FileSpreadsheet, History, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import Dialogo from "../componentes/Dialogo";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import FilaNombres from "../componentes/FilaNombres";
import ZonaCarga from "../componentes/ZonaCarga";
import type { AccionConsolidar, EstadoConsolidar } from "../estado/consolidacion";
import { ErrorApi, apiConsolidacion, comprobarTamano } from "../servicios/api";
import { bytes, momentoLegible, numero } from "../servicios/formato";
import type { CambioHoja } from "../tipos/api";

interface Props {
  estado: EstadoConsolidar;
  despachar: (accion: AccionConsolidar) => void;
  asegurarSesion: () => Promise<string>;
}

export default function PasoBase({ estado, despachar, asegurarSesion }: Props) {
  const [cargando, setCargando] = useState(false);
  const [confirmarCambio, setConfirmarCambio] = useState(false);
  // Hay algo que perder si ya se aplicó alguna actualización o si hay
  // archivos devueltos cargados: entonces cambiar de base pregunta antes.
  const hayTrabajo = estado.version > 0 || estado.aportaciones.length > 0;

  async function cargar(archivo: File) {
    setCargando(true);
    despachar({ tipo: "error", valor: null });
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(archivo);
      const sesion = await asegurarSesion();
      despachar({ tipo: "base", valor: await apiConsolidacion.cargarBase(sesion, archivo, "consolidar") });
    } catch (error) {
      despachar({
        tipo: "error",
        valor:
          error instanceof ErrorApi
            ? `${archivo.name}: ${error.message}`
            : `No se pudo cargar ${archivo.name}.`,
      });
    } finally {
      setCargando(false);
    }
  }

  async function cambiarHoja(cambio: CambioHoja) {
    setCargando(true);
    try {
      const info = await apiConsolidacion.cambiarHojaBase(
        await asegurarSesion(),
        cambio,
      );
      despachar({ tipo: "base", valor: info });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo volver a leer el archivo.",
      });
    } finally {
      setCargando(false);
    }
  }

  const base = estado.base;

  if (!base) {
    return (
      <div className="flex flex-col gap-5">
        <Alerta tono="info">
          El archivo se queda guardado en esta
          sesión y podrá actualizarlo con tantos archivos devueltos como haga falta, sin
          volver a subirlo.
        </Alerta>
        <ZonaCarga etiqueta="archivo base" cargando={cargando} onArchivo={cargar} />
        <p className="pie">
          Para conservar el formato del archivo (colores, anchos, validaciones, fórmulas)
          debe ser un <strong>.xlsx</strong>. Se admiten también .xls y .csv, pero entonces
          el resultado se descarga sin formato.
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <Dialogo
        abierto={confirmarCambio}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo="¿Cambiar el archivo base?"
        textoConfirmar="Descartar y cambiar"
        onCancelar={() => setConfirmarCambio(false)}
        onConfirmar={() => {
          setConfirmarCambio(false);
          despachar({ tipo: "base", valor: null });
        }}
      >
        {estado.version > 0
          ? `Se descartará la copia actualizada (versión ${estado.version}) y los archivos devueltos cargados. Si la necesita, descárguela antes desde el paso 4.`
          : "Se descartarán los archivos devueltos que ya cargó."}
      </Dialogo>

      <div className="rounded-(--radius-tarjeta) bg-superficie p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-3">
            <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg bg-acento-suave text-acento">
              <FileSpreadsheet size={18} />
            </span>
            <div className="min-w-0">
              <p className="truncate font-medium" title={base.nombre_mostrado}>
                {base.nombre_mostrado}
              </p>
              <p className="pie mt-0.5">
                {numero(base.filas)} filas · {base.columnas.length} columnas ·{" "}
                {bytes(base.tamano_bytes)}
                {estado.version > 0 && (
                  <>
                    {" · "}
                    <span className="font-medium text-acento">
                      actualizado {estado.version} {estado.version === 1 ? "vez" : "veces"}
                    </span>
                  </>
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() =>
              hayTrabajo ? setConfirmarCambio(true) : despachar({ tipo: "base", valor: null })
            }
            className="pulsable flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
          >
            <RefreshCw size={13} />
            Cambiar base
          </button>
        </div>

        {base.hojas.length > 1 && (
          <label className="mt-4 flex flex-wrap items-center gap-2 text-sm">
            <span className="text-tenue">Hoja</span>
            <select
              value={base.hoja_activa ?? ""}
              disabled={cargando || estado.version > 0}
              onChange={(evento) => cambiarHoja({ hoja: evento.target.value })}
              className="rounded-(--radius-control) border border-borde bg-elevada px-3 py-1.5 text-sm font-medium disabled:text-tenue"
            >
              {base.hojas.map((hoja) => (
                <option key={hoja} value={hoja}>
                  {hoja}
                </option>
              ))}
            </select>
            {estado.version > 0 && (
              <span className="pie">
                No se puede cambiar de hoja con cambios ya aplicados.
              </span>
            )}
          </label>
        )}

        <div className="mt-4">
          <FilaNombres
            info={base}
            cargando={cargando}
            impedimento={
              estado.version > 0 ? "No se puede cambiar con cambios ya aplicados." : undefined
            }
            pedir={async () => apiConsolidacion.primerasFilasBase(await asegurarSesion())}
            onUsar={(fila) => cambiarHoja({ fila_cabecera: fila })}
          />
        </div>

        {base.avisos.map((aviso) => (
          <div key={aviso} className="mt-4">
            <Alerta tono="aviso">{aviso}</Alerta>
          </div>
        ))}

        <div className="mt-4">
          <p className="pie mb-2 font-medium">Primeras filas</p>
          <TablaVistaPrevia
            columnas={base.vista_previa.columnas}
            filas={base.vista_previa.filas}
          />
        </div>
      </div>

      {estado.bitacora.length > 0 && (
        <Tarjeta
          titulo="Actualizaciones aplicadas"
          descripcion="Qué se integró en esta base y cuándo."
        >
          <ul className="flex flex-col gap-2">
            {estado.bitacora.map((entrada) => (
              <li
                key={entrada.version}
                className="flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-lg bg-relleno/70 px-3 py-2 text-sm"
              >
                <span className="flex items-center gap-1.5 font-medium text-acento">
                  <History size={13} />v{entrada.version}
                </span>
                <span>
                  {numero(entrada.aplicados)}{" "}
                  {entrada.aplicados === 1 ? "cambio" : "cambios"}
                </span>
                <span className="text-tenue">desde {entrada.aportaciones.join(", ")}</span>
                <time dateTime={entrada.momento.replace(" ", "T")} className="pie ml-auto tabular-nums">
                  {momentoLegible(entrada.momento)}
                </time>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}
    </div>
  );
}
