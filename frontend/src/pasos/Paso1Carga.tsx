import { FileSpreadsheet, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import Dialogo from "../componentes/Dialogo";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import FilaNombres from "../componentes/FilaNombres";
import ZonaCarga from "../componentes/ZonaCarga";
import type { Accion, EstadoAsistente } from "../estado/asistente";
import { ErrorApi, api, comprobarTamano } from "../servicios/api";
import { bytes, delimitadorLegible, numero } from "../servicios/formato";
import type { CambioHoja, InfoArchivo, PrimerasFilas, Ranura } from "../tipos/api";

interface Props {
  estado: EstadoAsistente;
  despachar: (accion: Accion) => void;
  asegurarSesion: () => Promise<string>;
  /** Pregunta antes si se van a perder decisiones tomadas a mano. */
  descartando: (hacer: () => void) => void;
}

const ETIQUETAS: Record<Ranura, string> = { a: "Archivo A", b: "Archivo B" };

export default function Paso1Carga({ estado, despachar, asegurarSesion, descartando }: Props) {
  const [cargando, setCargando] = useState<Ranura | null>(null);
  const [aCambiar, setACambiar] = useState<Ranura | null>(null);

  /** Cambiar un archivo tira el resultado del cruce: si lo hay, se pregunta. */
  function pedirCambio(ranura: Ranura) {
    if (estado.resumen) setACambiar(ranura);
    else despachar({ tipo: "archivo", ranura, valor: null });
  }

  async function subir(ranura: Ranura, archivo: File) {
    setCargando(ranura);
    despachar({ tipo: "error", valor: null });
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(archivo);
      const sesion = await asegurarSesion();
      const info = await api.subirArchivo(sesion, ranura, archivo, "cruzar");
      despachar({ tipo: "archivo", ranura, valor: info });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cargar el archivo.",
      });
    } finally {
      setCargando(null);
    }
  }

  async function cambiarHoja(ranura: Ranura, cambio: CambioHoja) {
    setCargando(ranura);
    try {
      const info = await api.cambiarHoja(estado.sesion!, ranura, cambio);
      despachar({ tipo: "archivo", ranura, valor: info });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo volver a leer el archivo.",
      });
    } finally {
      setCargando(null);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <Dialogo
        abierto={aCambiar !== null}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo={`¿Cambiar el ${aCambiar ? ETIQUETAS[aCambiar] : "archivo"}?`}
        textoConfirmar="Cambiar"
        onCancelar={() => setACambiar(null)}
        onConfirmar={() => {
          if (aCambiar) despachar({ tipo: "archivo", ranura: aCambiar, valor: null });
          setACambiar(null);
        }}
      >
        Se descartará el resultado del cruce que ya tiene
        {estado.decisiones.length > 0 && ", con lo que revisó a mano"}. Si lo necesita, descárguelo antes.
      </Dialogo>
      {(["a", "b"] as Ranura[]).map((ranura) => {
        const info = estado.archivos[ranura];
        return (
          <div key={ranura} className="flex flex-col gap-3">
            <h3 className="titular">{ETIQUETAS[ranura]}</h3>
            {info ? (
              <ResumenArchivo
                info={info}
                cargando={cargando === ranura}
                pedirFilas={() => api.primerasFilas(estado.sesion!, ranura)}
                onCambiarHoja={(cambio) => descartando(() => void cambiarHoja(ranura, cambio))}
                onQuitar={() => pedirCambio(ranura)}
              />
            ) : (
              <ZonaCarga
                etiqueta={ETIQUETAS[ranura]}
                cargando={cargando === ranura}
                onArchivo={(archivo) => subir(ranura, archivo)}
              />
            )}
          </div>
        );
      })}
    </div>
  );
}

interface PropsResumen {
  info: InfoArchivo;
  cargando: boolean;
  /** Las primeras filas del archivo, para elegir la de los nombres. */
  pedirFilas: () => Promise<PrimerasFilas>;
  onCambiarHoja: (cambio: CambioHoja) => void;
  onQuitar: () => void;
}

export function ResumenArchivo({ info, cargando, pedirFilas, onCambiarHoja, onQuitar }: PropsResumen) {
  return (
    <div className="flex flex-col gap-4 rounded-(--radius-tarjeta) bg-superficie p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg bg-acento-suave text-acento">
            <FileSpreadsheet size={18} />
          </span>
          <div className="min-w-0">
            <p className="truncate font-medium" title={info.nombre_mostrado}>
              {info.nombre_mostrado}
            </p>
            <p className="pie mt-0.5">
              {numero(info.filas)} filas · {info.columnas.length} columnas ·{" "}
              {bytes(info.tamano_bytes)}
              {info.delimitador && ` · ${delimitadorLegible(info.delimitador)}`}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onQuitar}
          className="pulsable flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
        >
          <RefreshCw size={13} />
          Cambiar
        </button>
      </div>

      {info.hojas.length > 1 && (
        <label className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-tenue">Hoja</span>
          <select
            value={info.hoja_activa ?? ""}
            disabled={cargando}
            onChange={(evento) => onCambiarHoja({ hoja: evento.target.value })}
            className="rounded-(--radius-control) border border-borde bg-elevada px-3 py-1.5 text-sm font-medium disabled:text-tenue"
          >
            {info.hojas.map((hoja) => (
              <option key={hoja} value={hoja}>
                {hoja}
              </option>
            ))}
          </select>
          {cargando && <span className="pie">Releyendo…</span>}
        </label>
      )}

      <FilaNombres
        info={info}
        cargando={cargando}
        pedir={pedirFilas}
        onUsar={(fila) => onCambiarHoja({ fila_cabecera: fila })}
      />

      {info.avisos.map((aviso) => (
        <Alerta key={aviso} tono="aviso">
          {aviso}
        </Alerta>
      ))}

      <div>
        <p className="pie mb-2 font-medium">Primeras filas</p>
        <TablaVistaPrevia
          columnas={info.vista_previa.columnas}
          filas={info.vista_previa.filas}
        />
      </div>
    </div>
  );
}
