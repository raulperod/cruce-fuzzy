import { FileSpreadsheet, X } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import ZonaCarga from "../componentes/ZonaCarga";
import type { AccionConsolidar, EstadoConsolidar } from "../estado/consolidacion";
import { ErrorApi, apiConsolidacion, comprobarTamano } from "../servicios/api";
import { bytes, numero } from "../servicios/formato";

interface Props {
  estado: EstadoConsolidar;
  despachar: (accion: AccionConsolidar) => void;
  asegurarSesion: () => Promise<string>;
}

export default function PasoAportaciones({ estado, despachar, asegurarSesion }: Props) {
  const [cargando, setCargando] = useState(0);

  async function cargar(archivo: File) {
    setCargando((cuantos) => cuantos + 1);
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(archivo);
      const sesion = await asegurarSesion();
      const info = await apiConsolidacion.cargarAportacion(sesion, archivo);
      // Se lee el estado del servidor para no depender del orden en que
      // terminan varias subidas lanzadas a la vez.
      const actual = await apiConsolidacion.estado(sesion);
      despachar({ tipo: "aportaciones", valor: actual.aportaciones });
      return info;
    } catch (error) {
      despachar({
        tipo: "error",
        valor:
          error instanceof ErrorApi
            ? `${archivo.name}: ${error.message}`
            : `No se pudo cargar ${archivo.name}.`,
      });
    } finally {
      setCargando((cuantos) => cuantos - 1);
    }
  }

  async function quitar(ranura: string) {
    try {
      const sesion = await asegurarSesion();
      await apiConsolidacion.quitarAportacion(sesion, ranura);
      const actual = await apiConsolidacion.estado(sesion);
      despachar({ tipo: "aportaciones", valor: actual.aportaciones });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo quitar el archivo.",
      });
    }
  }

  const columnasBase = new Set(estado.base?.columnas.map((c) => c.nombre) ?? []);

  return (
    <div className="flex flex-col gap-5">
      <Alerta tono="info">
        Puede cargar <strong>varios archivos a la vez</strong> y aplicarlos en una sola
        pasada. Si dos proponen valores distintos para la misma celda se marcará como
        conflicto y no se aplicará ninguno hasta que usted elija.
      </Alerta>

      <ZonaCarga
        etiqueta="archivo o archivos devueltos"
        cargando={cargando > 0}
        onArchivo={cargar}
        multiple
        compacta={estado.aportaciones.length > 0}
      />

      {estado.aportaciones.length > 0 && (
        <div className="rounded-(--radius-tarjeta) bg-superficie">
          <header className="px-5 pt-4 pb-1">
            <h3 className="titular">
              {estado.aportaciones.length}{" "}
              {estado.aportaciones.length === 1 ? "archivo cargado" : "archivos cargados"}
            </h3>
          </header>
          <ul className="divide-y divide-borde px-5 pb-1">
            {estado.aportaciones.map((archivo) => {
              const comunes = archivo.columnas.filter((c) => columnasBase.has(c.nombre)).length;
              return (
                <li
                  key={archivo.ranura}
                  className="flex flex-wrap items-center gap-3 py-3"
                >
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-acento-suave text-acento">
                    <FileSpreadsheet size={15} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium" title={archivo.nombre_mostrado}>
                      {archivo.nombre_mostrado}
                    </p>
                    <p className="pie">
                      {numero(archivo.filas)} filas · {archivo.columnas.length} columnas ·{" "}
                      {bytes(archivo.tamano_bytes)}
                      {archivo.hoja_activa && ` · hoja «${archivo.hoja_activa}»`}
                      {comunes > 0 && ` · ${comunes} columnas con el mismo nombre que la base`}
                    </p>
                    {archivo.avisos.map((aviso) => (
                      <p key={aviso} className="mt-1 text-[0.8125rem] text-alerta">
                        {aviso}
                      </p>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={() => quitar(archivo.ranura)}
                    aria-label={`Quitar ${archivo.nombre_mostrado}`}
                    className="pulsable rounded-full p-1.5 text-tenue hover:bg-fallo-suave hover:text-fallo"
                  >
                    <X size={16} />
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {estado.version > 0 && estado.aportaciones.length === 0 && (
        <Alerta tono="exito" titulo="Base actualizada">
          Se aplicaron los cambios de la tanda anterior. Cargue los siguientes archivos
          devueltos para continuar, o vaya al paso 4 para descargar la base.
        </Alerta>
      )}
    </div>
  );
}
