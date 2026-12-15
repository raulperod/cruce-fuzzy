import { ChevronLeft, ChevronRight, RotateCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useReducer, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoError from "../componentes/AvisoError";
import Boton from "../componentes/Boton";
import { CargarConfiguracion, FranjaConfiguracion } from "../componentes/Configuracion";
import Dialogo from "../componentes/Dialogo";
import IndicadorPasos from "../componentes/IndicadorPasos";
import {
  BarraAcciones,
  EncabezadoPaso,
  PistaAccion,
  RanuraAccion,
  useDireccionPaso,
} from "../componentes/Pantalla";
import {
  CAMPOS_LIMPIAR,
  type EstadoLimpiar,
  MAX_COLUMNAS,
  PASOS,
  type Paso,
  estadoInicial,
  AVISO_DESCARTAR,
  enMarcha as tareaEnMarcha,
  haceAlgo,
  previaVigente,
  resultadoSinDescargar,
  puedeAvanzar,
  reductor,
} from "../estado/limpiar";
import { ErrorApi, apiConfiguracion, apiLimpieza } from "../servicios/api";
import {
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
  porConfirmar,
} from "../servicios/configuracion";
import { plural } from "../servicios/formato";
import { guardar, leerGuardado } from "../servicios/persistencia";
import type { ArchivoConfiguracion } from "../tipos/configuracion";
import PasoArchivoLimpiar from "./PasoArchivoLimpiar";
import PasoColumnasLimpiar from "./PasoColumnasLimpiar";
import PasoResultadoLimpiar from "./PasoResultadoLimpiar";
import { useVistaPrevia } from "./useVistaPrevia";

interface Props {
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
}

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Suba el archivo que quiere dejar limpio. Se descarga una copia; el suyo no se toca.",
  2: "Marque las columnas que quiere limpiar y elija qué hacer con cada una. Verá qué cambia antes de descargar.",
  3: "Genere el archivo limpio y descárguelo: el mismo archivo, con sólo esas celdas corregidas.",
};

export default function AsistenteLimpiar({ asegurarSesion, onInicio }: Props) {
  const [estado, despachar] = useReducer(
    reductor,
    estadoInicial,
    (inicial) => leerGuardado<EstadoLimpiar>("limpiar") ?? inicial,
  );
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  useEffect(() => guardar("limpiar", { ...estado, error: null }), [estado]);

  /** La sesión la gestiona la aplicación; aquí sólo se guarda para los pasos. */
  const asegurarYGuardar = useCallback(async () => {
    const identificador = await asegurarSesion();
    if (!estado.sesion) despachar({ tipo: "sesion", valor: identificador });
    return identificador;
  }, [asegurarSesion, estado.sesion]);

  // Cada archivo (u hoja) que llega trae sus columnas: cuáles se pueden limpiar.
  const huellaArchivo = estado.archivo
    ? `${estado.archivo.nombre_mostrado}|${estado.archivo.hoja_activa ?? ""}|${estado.archivo.filas}`
    : "";
  const faltanColumnas = Boolean(estado.archivo) && !estado.columnas;
  // Si falla, se dice y se ofrece reintentar: sin las columnas no se avanza.
  const [errorColumnas, setErrorColumnas] = useState<string | null>(null);
  const [intentoColumnas, setIntentoColumnas] = useState(0);
  useEffect(() => {
    if (!faltanColumnas || !estado.sesion) return;
    let vigente = true;
    setErrorColumnas(null);
    apiLimpieza
      .columnas(estado.sesion)
      .then((respuesta) => {
        if (vigente) despachar({ tipo: "columnas", valor: respuesta });
      })
      .catch((error) => {
        if (vigente) {
          setErrorColumnas(
            error instanceof ErrorApi ? error.message : "No se pudieron leer las columnas.",
          );
        }
      });
    return () => {
      vigente = false;
    };
  }, [faltanColumnas, huellaArchivo, estado.sesion, intentoColumnas]);

  const vistaPrevia = useVistaPrevia(estado, despachar);

  // --- Configuración guardada --------------------------------------------
  const [leyendoConfiguracion, setLeyendoConfiguracion] = useState(false);
  // Cargar una configuración cambia la limpieza: con un archivo limpio sin
  // descargar, se pregunta antes, como cualquier otro cambio.
  const [configuracionAConfirmar, setConfiguracionAConfirmar] = useState<File | null>(null);

  function pedirConfiguracion(archivo: File) {
    if (resultadoSinDescargar(estado)) setConfiguracionAConfirmar(archivo);
    else cargarConfiguracion(archivo);
  }

  async function cargarConfiguracion(archivo: File) {
    setLeyendoConfiguracion(true);
    despachar({ tipo: "error", valor: null });
    try {
      const datos = await leerArchivoConfiguracion(archivo);
      const sesion = await asegurarYGuardar();
      const respuesta = await apiConfiguracion.resolver(sesion, "limpiar", datos);
      // Se guarda pendiente: se empareja abajo, en cuanto se sabe qué columnas
      // del archivo se pueden limpiar.
      despachar({
        tipo: "configuracionCargada",
        valor: {
          nombre: respuesta.nombre ?? archivo.name.replace(/\.crucefuzzy\.json$|\.json$/i, ""),
          archivo: datos as ArchivoConfiguracion,
          columnas: respuesta.columnas,
          confirmadas: [],
        },
        opciones: respuesta.opciones,
      });
    } catch (error) {
      despachar({ tipo: "error", valor: mensajeConfiguracion(error) });
    } finally {
      setLeyendoConfiguracion(false);
    }
  }

  const hayPendientes = Boolean(
    estado.configuracion?.columnas.some((c) => c.estado === "pendiente"),
  );
  const archivoConfiguracion = estado.configuracion?.archivo;
  const conColumnas = Boolean(estado.columnas);
  useEffect(() => {
    if (!archivoConfiguracion || !hayPendientes || !estado.sesion || !conColumnas) return;
    let vigente = true;
    apiConfiguracion
      .resolver(estado.sesion, "limpiar", archivoConfiguracion)
      .then((respuesta) => {
        if (vigente) despachar({ tipo: "configuracionResuelta", columnas: respuesta.columnas });
      })
      .catch((error) => {
        // Sin avisar, la configuración se quedaba «pendiente» sin más.
        if (vigente) despachar({ tipo: "error", valor: mensajeResolverConfiguracion(error) });
      });
    return () => {
      vigente = false;
    };
  }, [huellaArchivo, hayPendientes, archivoConfiguracion, estado.sesion, conColumnas]);

  // Mientras se escribe el archivo limpio, salir del paso dejaría la tarea
  // corriendo en el servidor sin nadie que la espere: se cancela desde el paso.
  const enMarcha = tareaEnMarcha(estado);

  const alcanzable = (paso: number) => {
    if (enMarcha) return paso === estado.paso;
    if (paso <= estado.paso) return true;
    for (let anterior = 1; anterior < paso; anterior += 1) {
      if (!puedeAvanzar(estado, anterior as Paso)) return false;
    }
    return true;
  };

  const titulo = PASOS.find((paso) => paso.numero === estado.paso)?.titulo ?? "";
  const sinConfirmar = porConfirmar(estado.configuracion, CAMPOS_LIMPIAR).length;

  function pista(): string | null {
    if (estado.paso === 1) {
      if (!estado.archivo) return "Cargue el archivo para continuar";
      return errorColumnas ? "No se pudieron leer las columnas" : "Leyendo las columnas…";
    }
    if (estado.elegidas.length === 0) return "Marque al menos una columna";
    if (estado.elegidas.length > MAX_COLUMNAS) {
      return `Como máximo ${MAX_COLUMNAS} columnas a la vez`;
    }
    if (!estado.elegidas.every(haceAlgo)) return "Elija qué limpiar en cada columna marcada";
    if (sinConfirmar > 0) {
      return `Confirme ${plural(sinConfirmar, "columna sugerida", "columnas sugeridas")}`;
    }
    if (!previaVigente(estado)) {
      return vistaPrevia.errorPrevia ? "No se pudo calcular qué cambia" : "Calculando qué cambia…";
    }
    return "Con estas opciones no cambia ninguna celda";
  }

  return (
    <>
      <div className="mb-8">
        <IndicadorPasos
          pasos={PASOS}
          actual={estado.paso}
          onIr={(paso) => despachar({ tipo: "paso", valor: paso as Paso })}
          alcanzable={alcanzable}
        />
      </div>

      {estado.configuracion && (
        <FranjaConfiguracion
          enUso={estado.configuracion}
          campos={CAMPOS_LIMPIAR}
          onQuitar={() => despachar({ tipo: "quitarConfiguracion" })}
        />
      )}

      <Dialogo
        abierto={configuracionAConfirmar !== null}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo="¿Cambiar la limpieza?"
        textoConfirmar="Cambiar"
        onCancelar={() => setConfiguracionAConfirmar(null)}
        onConfirmar={() => {
          if (configuracionAConfirmar) cargarConfiguracion(configuracionAConfirmar);
          setConfiguracionAConfirmar(null);
        }}
      >
        {AVISO_DESCARTAR}
      </Dialogo>

      <RanuraAccion.Provider value={ranura}>
        <div key={estado.paso} className="paso" data-direccion={direccion}>
          <EncabezadoPaso
            titulo={titulo}
            descripcion={DESCRIPCIONES[estado.paso]}
            naturaleza={estado.paso === 3 ? "lectura" : undefined}
          />

          {estado.error && <AvisoError mensaje={estado.error} />}

          {estado.paso === 1 && (
            <>
              <PasoArchivoLimpiar
                estado={estado}
                despachar={despachar}
                asegurarSesion={asegurarYGuardar}
              />
              {errorColumnas && faltanColumnas && (
                <div className="mt-3">
                  <Alerta tono="error" titulo="No se pudieron leer las columnas">
                    <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
                      <span>{errorColumnas}</span>
                      <button
                        type="button"
                        onClick={() => setIntentoColumnas((n) => n + 1)}
                        className="pulsable inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 font-medium text-acento hover:bg-relleno"
                      >
                        <RotateCw size={14} aria-hidden />
                        Volver a intentarlo
                      </button>
                    </span>
                  </Alerta>
                </div>
              )}
              <CargarConfiguracion
                onArchivo={pedirConfiguracion}
                cargando={leyendoConfiguracion}
              />
            </>
          )}
          {estado.paso === 2 && (
            <PasoColumnasLimpiar
              estado={estado}
              despachar={despachar}
              vistaPrevia={vistaPrevia}
              onCargarConfiguracion={pedirConfiguracion}
              leyendoConfiguracion={leyendoConfiguracion}
            />
          )}
          {estado.paso === 3 && <PasoResultadoLimpiar estado={estado} despachar={despachar} />}
        </div>
      </RanuraAccion.Provider>

      <BarraAcciones
        ranura={setRanura}
        atras={
          <Boton
            tono="sutil"
            icono={<ChevronLeft size={17} />}
            disabled={enMarcha}
            onClick={() =>
              estado.paso === 1
                ? onInicio()
                : despachar({ tipo: "paso", valor: (estado.paso - 1) as Paso })
            }
          >
            Atrás
          </Boton>
        }
      >
        {estado.paso < 3 && !puedeAvanzar(estado, estado.paso) && (
          <PistaAccion>{pista()}</PistaAccion>
        )}
        {estado.paso < 3 && (
          <Boton
            disabled={!puedeAvanzar(estado, estado.paso)}
            onClick={() => despachar({ tipo: "paso", valor: (estado.paso + 1) as Paso })}
          >
            Continuar
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}
