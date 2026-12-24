import { ChevronLeft, ChevronRight, FileSpreadsheet, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import AvisoError from "../componentes/AvisoError";
import Boton from "../componentes/Boton";
import IndicadorPasos from "../componentes/IndicadorPasos";
import {
  BarraAcciones,
  EncabezadoPaso,
  PistaAccion,
  RanuraAccion,
  useDireccionPaso,
} from "../componentes/Pantalla";
import SepararPorColumnas from "../componentes/SepararPorColumnas";
import TablaVistaPrevia from "../componentes/TablaVistaPrevia";
import Tarjeta from "../componentes/Tarjeta";
import Alerta from "../componentes/Alerta";
import FilaNombres from "../componentes/FilaNombres";
import ZonaCarga from "../componentes/ZonaCarga";
import { ErrorApi, apiConsolidacion, comprobarTamano } from "../servicios/api";
import { bytes, numero } from "../servicios/formato";
import { guardar, leerGuardado } from "../servicios/persistencia";
import type { CambioHoja, InfoArchivo } from "../tipos/api";
import { CargarConfiguracion, FranjaConfiguracion } from "../componentes/Configuracion";
import { apiConfiguracion } from "../servicios/api";
import {
  fusionarResolucion,
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
} from "../servicios/configuracion";
import type { ArchivoConfiguracion, ConfiguracionEnUso } from "../tipos/configuracion";

interface Props {
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
}

interface Guardado {
  paso: Paso;
  archivo: InfoArchivo | null;
  configuracion?: ConfiguracionEnUso | null;
}

type Paso = 1 | 2;

const PASOS = [
  { numero: 1, titulo: "Archivo" },
  { numero: 2, titulo: "Separar" },
];

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Cargue el libro de Excel que quiere repartir.",
  2: "Elija por qué columnas se reparte. Se descarga un .zip con un archivo por valor.",
};

/** Separar un archivo sin consolidar nada: la misma operación que el paso 4 de
 *  la consolidación, pero sobre el archivo tal y como se sube.
 *
 *  En el servidor el archivo ocupa la ranura del archivo base de la
 *  consolidación, que es sobre la que trabaja la separación. No se pisa con el
 *  asistente de consolidación porque cada tarea tiene su propia sesión. */
export default function AsistenteSeparar({ asegurarSesion, onInicio }: Props) {
  const [guardado] = useState(() => leerGuardado<Guardado>("separar"));
  const [paso, setPaso] = useState<Paso>(guardado?.paso ?? 1);
  const [archivo, setArchivo] = useState<InfoArchivo | null>(guardado?.archivo ?? null);
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [configuracion, setConfiguracion] = useState<ConfiguracionEnUso | null>(
    guardado?.configuracion ?? null,
  );
  const [leyendoConfiguracion, setLeyendoConfiguracion] = useState(false);
  const direccion = useDireccionPaso(paso);

  const avisarError = useCallback((mensaje: string | null) => setError(mensaje), []);

  useEffect(
    () => guardar("separar", { paso, archivo, configuracion } satisfies Guardado),
    [paso, archivo, configuracion],
  );

  // --- Configuración guardada --------------------------------------------
  async function cargarConfiguracion(elegido: File) {
    setLeyendoConfiguracion(true);
    setError(null);
    try {
      const datos = await leerArchivoConfiguracion(elegido);
      const respuesta = await apiConfiguracion.resolver(await asegurarSesion(), "separar", datos);
      setConfiguracion({
        nombre: respuesta.nombre ?? elegido.name.replace(/\.crucefuzzy\.json$|\.json$/i, ""),
        archivo: datos as ArchivoConfiguracion,
        columnas: respuesta.columnas,
        confirmadas: [],
      });
    } catch (fallo) {
      setError(mensajeConfiguracion(fallo));
    } finally {
      setLeyendoConfiguracion(false);
    }
  }

  // Al llegar un archivo, la configuración se empareja con él.
  const hayPendientes = Boolean(configuracion?.columnas.some((c) => c.estado === "pendiente"));
  const archivoConfiguracion = configuracion?.archivo;
  useEffect(() => {
    if (!archivoConfiguracion || !hayPendientes || !archivo) return;
    let vigente = true;
    asegurarSesion()
      .then((sesion) => apiConfiguracion.resolver(sesion, "separar", archivoConfiguracion))
      .then((respuesta) => {
        if (!vigente) return;
        setConfiguracion((actual) =>
          actual
            ? { ...actual, columnas: fusionarResolucion(actual.columnas, respuesta.columnas).columnas }
            : actual,
        );
      })
      .catch((fallo) => {
        // Sin avisar, la configuración se quedaba «pendiente» sin más.
        if (vigente) setError(mensajeResolverConfiguracion(fallo));
      });
    return () => {
      vigente = false;
    };
  }, [archivo, hayPendientes, archivoConfiguracion, asegurarSesion]);

  /** Otro archivo: lo que la configuración encontró en el anterior ya no vale. */
  const olvidarResolucion = useCallback(() => {
    setConfiguracion((actual) =>
      actual
        ? {
            ...actual,
            columnas: actual.columnas.map((c) => ({
              ...c,
              estado: "pendiente",
              columna: null,
              parecido: null,
            })),
            confirmadas: [],
          }
        : actual,
    );
  }, []);

  const confirmarSugerencia = useCallback((clave: string) => {
    setConfiguracion((actual) =>
      actual && !actual.confirmadas.includes(clave)
        ? { ...actual, confirmadas: [...actual.confirmadas, clave] }
        : actual,
    );
  }, []);

  async function cargar(elegido: File) {
    // El selector de archivos ya filtra por .xlsx, pero al arrastrar llega
    // cualquier cosa: mejor avisar aquí que después de subirlo.
    if (!elegido.name.toLowerCase().endsWith(".xlsx")) {
      setError(
        "Para separar conservando el formato hace falta un libro .xlsx. Si tiene un .xls o " +
          "un .csv, ábralo en Excel y guárdelo como «Libro de Excel (.xlsx)».",
      );
      return;
    }
    setCargando(true);
    setError(null);
    try {
      // Antes de pedir la sesión: un archivo que no cabe no envía nada.
      comprobarTamano(elegido);
      const sesion = await asegurarSesion();
      setArchivo(await apiConsolidacion.cargarBase(sesion, elegido, "separar"));
      olvidarResolucion();
    } catch (fallo) {
      setError(
        fallo instanceof ErrorApi
          ? `${elegido.name}: ${fallo.message}`
          : `No se pudo cargar ${elegido.name}.`,
      );
    } finally {
      setCargando(false);
    }
  }

  async function cambiarHoja(cambio: CambioHoja) {
    setCargando(true);
    setError(null);
    try {
      setArchivo(await apiConsolidacion.cambiarHojaBase(await asegurarSesion(), cambio));
      olvidarResolucion();
    } catch (fallo) {
      setError(fallo instanceof ErrorApi ? fallo.message : "No se pudo volver a leer el archivo.");
    } finally {
      setCargando(false);
    }
  }

  // Cambia cuando cambia lo que la configuración propone: el componente de
  // separar se rehace con esas columnas como punto de partida.
  // Se guarda aparte para que «Dejar de usarla» (configuración a null) no la
  // cambie: eso rehará el componente y borraría las columnas elegidas.
  const [huellaResolucion, setHuellaResolucion] = useState("");
  const huellaActual = configuracion?.columnas
    .map((c) => `${c.estado}:${c.columna ?? ""}`)
    .join(",");
  useEffect(() => {
    if (huellaActual !== undefined) setHuellaResolucion(huellaActual);
  }, [huellaActual]);

  // Mientras se separa, salir del paso la dejaría corriendo en el servidor sin
  // nadie que la espere: la barra de pasos se bloquea, como en las demás tareas.
  const [separando, setSeparando] = useState(false);

  function irA(destino: Paso) {
    setError(null);
    setPaso(destino);
  }

  return (
    <>
      <div className="mb-8">
        <IndicadorPasos
          actual={paso}
          pasos={PASOS}
          onIr={(destino) => irA(destino as Paso)}
          alcanzable={(destino) =>
            separando ? destino === paso : destino === 1 || Boolean(archivo)
          }
        />
      </div>

      {configuracion && (
        <FranjaConfiguracion
          enUso={configuracion}
          campos={["columnas"]}
          onQuitar={() => setConfiguracion(null)}
        />
      )}

      <RanuraAccion.Provider value={ranura}>
      <div key={paso} className="paso" data-direccion={direccion}>
        <EncabezadoPaso
          titulo={PASOS[paso - 1].titulo}
          descripcion={DESCRIPCIONES[paso]}
          naturaleza={paso === 2 ? "lectura" : undefined}
        />

        {error && <AvisoError mensaje={error} />}

        {paso === 1 && !archivo && (
          <div className="flex flex-col gap-5">
            <ZonaCarga
              etiqueta="archivo a separar"
              cargando={cargando}
              onArchivo={cargar}
              soloXlsx
            />
            <CargarConfiguracion
              onArchivo={cargarConfiguracion}
              cargando={leyendoConfiguracion}
            />
            <p className="pie">
              Cada archivo generado conserva el formato del original: colores, anchos, listas
              desplegables, formato condicional, fórmulas y la fila de encabezados fija. El
              archivo que sube no se modifica.
            </p>
          </div>
        )}

        {paso === 1 && archivo && (
          <div className="rounded-(--radius-tarjeta) bg-superficie p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex min-w-0 items-start gap-3">
                <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg bg-acento-suave text-acento">
                  <FileSpreadsheet size={18} />
                </span>
                <div className="min-w-0">
                  <p className="truncate font-medium" title={archivo.nombre_mostrado}>
                    {archivo.nombre_mostrado}
                  </p>
                  <p className="pie mt-0.5">
                    {numero(archivo.filas)} filas · {archivo.columnas.length} columnas ·{" "}
                    {bytes(archivo.tamano_bytes)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  setArchivo(null);
                  setError(null);
                }}
                className="pulsable flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
              >
                <RefreshCw size={13} />
                Cambiar archivo
              </button>
            </div>

            {archivo.hojas.length > 1 && (
              <label className="mt-4 flex flex-wrap items-center gap-2 text-sm">
                <span className="text-tenue">Hoja</span>
                <select
                  value={archivo.hoja_activa ?? ""}
                  disabled={cargando}
                  onChange={(evento) => cambiarHoja({ hoja: evento.target.value })}
                  className="rounded-(--radius-control) border border-borde bg-elevada px-3 py-1.5 text-sm font-medium"
                >
                  {archivo.hojas.map((hoja) => (
                    <option key={hoja} value={hoja}>
                      {hoja}
                    </option>
                  ))}
                </select>
                <span className="pie">Se separa sólo esta hoja.</span>
              </label>
            )}

            <div className="mt-4">
              <FilaNombres
                info={archivo}
                cargando={cargando}
                pedir={async () => apiConsolidacion.primerasFilasBase(await asegurarSesion())}
                onUsar={(fila) => cambiarHoja({ fila_cabecera: fila })}
              />
              {archivo.avisos
                .filter((aviso) => aviso.startsWith("Los nombres de las columnas se tomaron"))
                .map((aviso) => (
                  <div key={aviso} className="mt-3">
                    <Alerta tono="aviso">{aviso}</Alerta>
                  </div>
                ))}
            </div>

            <div className="mt-4">
              <p className="pie mb-2 font-medium">Primeras filas</p>
              <TablaVistaPrevia
                columnas={archivo.vista_previa.columnas}
                filas={archivo.vista_previa.filas}
              />
            </div>
          </div>
        )}

        {paso === 1 && archivo && (
          <CargarConfiguracion
            onArchivo={cargarConfiguracion}
            cargando={leyendoConfiguracion}
          />
        )}

        {paso === 2 && archivo && (
          <Tarjeta
            titulo={archivo.nombre_mostrado}
            descripcion={`${numero(archivo.filas)} filas${
              archivo.hoja_activa && archivo.hojas.length > 1
                ? ` · hoja «${archivo.hoja_activa}»`
                : ""
            }`}
          >
            {/* La clave reinicia el formulario si se cambia de archivo o de hoja. */}
            <SepararPorColumnas
              key={`${archivo.nombre_mostrado}|${archivo.hoja_activa ?? ""}|${huellaResolucion}`}
              columnas={archivo.columnas}
              filas={archivo.filas}
              asegurarSesion={asegurarSesion}
              onError={avisarError}
              enBarra
              configuracion={configuracion}
              onConfirmar={confirmarSugerencia}
              guardable
              onEnMarcha={setSeparando}
            />
          </Tarjeta>
        )}

      </div>
      </RanuraAccion.Provider>

      <BarraAcciones
        ranura={setRanura}
        atras={
          <Boton
            tono="sutil"
            icono={<ChevronLeft size={17} />}
            disabled={separando}
            onClick={() => (paso === 1 ? onInicio() : irA(1))}
          >
            Atrás
          </Boton>
        }
      >
        {paso === 1 && !archivo && (
          <PistaAccion>Cargue un libro .xlsx para continuar</PistaAccion>
        )}
        {paso === 1 && (
          <Boton disabled={!archivo || cargando} onClick={() => irA(2)}>
            Continuar
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}
