import { ArrowDown, ArrowUp, FileSpreadsheet, Trash2 } from "lucide-react";
import { useRef, useState } from "react";

import Alerta from "../componentes/Alerta";
import BotonIcono from "../componentes/BotonIcono";
import { CLASE_CAMPO_COMPACTO } from "../componentes/Campo";
import Dialogo from "../componentes/Dialogo";
import FilaNombres from "../componentes/FilaNombres";
import ZonaCarga from "../componentes/ZonaCarga";
import type { Accion, EstadoUnir } from "../estado/unir";
import { ErrorApi, apiUnion, comprobarTamano } from "../servicios/api";
import { numero, plural } from "../servicios/formato";
import type { CambioHoja, InfoArchivo } from "../tipos/api";

interface Props {
  estado: EstadoUnir;
  despachar: (accion: Accion) => void;
  asegurarSesion: () => Promise<string>;
}

/** Algo que tiraría el archivo unido: si lo hay, se pregunta antes. */
type Pendiente =
  | { tipo: "quitar"; info: InfoArchivo }
  | { tipo: "mover"; info: InfoArchivo; direccion: -1 | 1 }
  | { tipo: "releer"; info: InfoArchivo; cambio: CambioHoja };

const TITULOS = {
  quitar: "¿Quitar el archivo?",
  mover: "¿Cambiar el orden?",
  releer: "¿Volver a leer el archivo?",
};

export default function PasoArchivosUnir({ estado, despachar, asegurarSesion }: Props) {
  const [subiendo, setSubiendo] = useState(0);
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [pendiente, setPendiente] = useState<Pendiente | null>(null);
  // Las subidas van de una en una: así la lista queda en el orden en que se
  // eligieron los archivos, no en el que el servidor termine de leerlos.
  const cola = useRef<Promise<void>>(Promise.resolve());
  // La sesión se guarda aquí en cuanto se conoce: las subidas de la cola usan
  // la función de cuando se encolaron, y sin esto la segunda (que se encoló
  // antes de que existiera la sesión) crearía otra y el archivo iría a parar
  // a una sesión distinta.
  const sesionConocida = useRef<string | null>(estado.sesion);
  sesionConocida.current ??= estado.sesion;

  function fallo(error: unknown, texto: string) {
    despachar({ tipo: "error", valor: error instanceof ErrorApi ? error.message : texto });
  }

  function subir(archivo: File) {
    setSubiendo((n) => n + 1);
    cola.current = cola.current.then(async () => {
      try {
        // Antes de pedir la sesión: un archivo que no cabe no envía nada.
        comprobarTamano(archivo);
        const sesion = sesionConocida.current ?? (await asegurarSesion());
        sesionConocida.current = sesion;
        despachar({ tipo: "archivoAnadido", valor: await apiUnion.subir(sesion, archivo) });
      } catch (error) {
        fallo(error, "No se pudo cargar el archivo.");
      } finally {
        setSubiendo((n) => n - 1);
      }
    });
  }

  async function cambiarHoja(info: InfoArchivo, cambio: CambioHoja) {
    setOcupado(info.ranura);
    try {
      despachar({
        tipo: "archivoCambiado",
        valor: await apiUnion.cambiarHoja(estado.sesion!, info.ranura, cambio),
      });
    } catch (error) {
      fallo(error, "No se pudo volver a leer el archivo.");
    } finally {
      setOcupado(null);
    }
  }

  async function quitar(info: InfoArchivo) {
    setOcupado(info.ranura);
    try {
      await apiUnion.quitar(estado.sesion!, info.ranura);
      despachar({ tipo: "archivoQuitado", ranura: info.ranura });
    } catch (error) {
      fallo(error, "No se pudo quitar el archivo.");
    } finally {
      setOcupado(null);
    }
  }

  async function mover(info: InfoArchivo, direccion: -1 | 1) {
    const ranuras = estado.archivos.map((a) => a.ranura as string);
    const desde = ranuras.indexOf(info.ranura);
    const hasta = desde + direccion;
    if (hasta < 0 || hasta >= ranuras.length) return;
    [ranuras[desde], ranuras[hasta]] = [ranuras[hasta], ranuras[desde]];
    setOcupado(info.ranura);
    try {
      await apiUnion.ordenar(estado.sesion!, ranuras);
      despachar({ tipo: "mover", ranura: info.ranura, direccion });
    } catch (error) {
      fallo(error, "No se pudo cambiar el orden.");
    } finally {
      setOcupado(null);
    }
  }

  function hacer(accion: Pendiente) {
    if (accion.tipo === "quitar") quitar(accion.info);
    else if (accion.tipo === "mover") mover(accion.info, accion.direccion);
    else cambiarHoja(accion.info, accion.cambio);
  }

  /** Quitar, mover o releer (otra hoja u otra fila de nombres) tira el archivo unido:
   *  si lo hay, se pregunta. */
  function pedir(accion: Pendiente) {
    if (estado.resumen) setPendiente(accion);
    else hacer(accion);
  }

  const primero = estado.archivos[0];
  const primeroNoExcel = primero && !primero.nombre_mostrado.toLowerCase().endsWith(".xlsx");

  return (
    <div className="flex flex-col gap-4">
      <Dialogo
        abierto={pendiente !== null}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo={TITULOS[pendiente?.tipo ?? "mover"]}
        textoConfirmar={pendiente?.tipo === "quitar" ? "Quitar" : "Cambiar"}
        onCancelar={() => setPendiente(null)}
        onConfirmar={() => {
          if (pendiente) hacer(pendiente);
          setPendiente(null);
        }}
      >
        Se descartará el archivo unido que ya tiene. Si lo necesita, descárguelo antes.
      </Dialogo>

      <ZonaCarga
        objeto="los archivos a unir"
        cargando={subiendo > 0}
        onArchivo={subir}
        multiple
        compacta={estado.archivos.length > 0}
      />

      {estado.archivos.length > 0 && (
        <>
          <p className="pie">
            El primero manda en el orden de las columnas y, si conserva el formato, en el aspecto
            del resultado. Cámbielo con las flechas.
          </p>
          <ol className="flex flex-col gap-2">
            {estado.archivos.map((info, indice) => (
              <li
                key={info.ranura}
                className="flex flex-col gap-2 rounded-tarjeta bg-superficie px-4 py-3"
              >
                <div className="flex items-center gap-3 max-sm:flex-wrap">
                  <span className="cifra flex size-7 shrink-0 items-center justify-center rounded-full bg-acento-suave text-nota font-semibold text-acento-oscuro">
                    {indice + 1}
                  </span>
                  <FileSpreadsheet size={18} aria-hidden className="shrink-0 text-tenue" />
                  <div className="min-w-0 flex-1">
                    <p className="line-clamp-2 font-medium break-all" title={info.nombre_mostrado}>
                      {info.nombre_mostrado}
                    </p>
                    <p className="pie">
                      {plural(info.filas, "fila", "filas")} ·{" "}
                      {plural(info.columnas.length, "columna", "columnas")}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center max-sm:w-full max-sm:justify-end">
                    <BotonIcono
                      etiqueta={`Subir ${info.nombre_mostrado}`}
                      title="Subir"
                      icono={<ArrowUp size={16} />}
                      disabled={indice === 0 || ocupado !== null}
                      onClick={() => pedir({ tipo: "mover", info, direccion: -1 })}
                    />
                    <BotonIcono
                      etiqueta={`Bajar ${info.nombre_mostrado}`}
                      title="Bajar"
                      icono={<ArrowDown size={16} />}
                      disabled={indice === estado.archivos.length - 1 || ocupado !== null}
                      onClick={() => pedir({ tipo: "mover", info, direccion: 1 })}
                    />
                    <BotonIcono
                      tono="peligro"
                      etiqueta={`Quitar ${info.nombre_mostrado}`}
                      title="Quitar"
                      icono={<Trash2 size={16} />}
                      disabled={ocupado !== null}
                      onClick={() => pedir({ tipo: "quitar", info })}
                    />
                  </div>
                </div>
                {info.hojas.length > 1 && (
                  <label className="flex flex-wrap items-center gap-2 pl-10 text-sm">
                    <span className="text-tenue">Hoja</span>
                    <select
                      value={info.hoja_activa ?? ""}
                      disabled={ocupado !== null}
                      onChange={(evento) =>
                        pedir({ tipo: "releer", info, cambio: { hoja: evento.target.value } })
                      }
                      className={`${CLASE_CAMPO_COMPACTO} max-w-full font-medium`}
                    >
                      {info.hojas.map((hoja) => (
                        <option key={hoja} value={hoja}>
                          {hoja}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <div className="pl-10">
                  <FilaNombres
                    info={info}
                    cargando={ocupado !== null}
                    pedir={() => apiUnion.primerasFilas(estado.sesion!, info.ranura)}
                    onUsar={(fila) =>
                      pedir({ tipo: "releer", info, cambio: { fila_cabecera: fila } })
                    }
                  />
                </div>
                {info.avisos.map((aviso) => (
                  <p key={aviso} className="pie pl-10 text-alerta">
                    {aviso}
                  </p>
                ))}
              </li>
            ))}
          </ol>
          {primeroNoExcel && (
            <Alerta tono="info">
              El primero no es un libro de Excel (.xlsx): el resultado saldrá sólo con los datos.
              Para conservar el formato, ponga primero un .xlsx con las flechas.
            </Alerta>
          )}
          <p className="pie">
            {numero(estado.archivos.reduce((total, info) => total + info.filas, 0))} filas en{" "}
            {plural(estado.archivos.length, "archivo", "archivos")}.
          </p>
        </>
      )}
    </div>
  );
}
