import { ChevronLeft, ChevronRight, RotateCw } from "lucide-react";
import { useCallback, useEffect, useReducer, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoError from "../componentes/AvisoError";
import Boton from "../componentes/Boton";
import { CargarConfiguracion, FranjaConfiguracion } from "../componentes/Configuracion";
import IndicadorPasos from "../componentes/IndicadorPasos";
import {
  BarraAcciones,
  EncabezadoPaso,
  PistaAccion,
  RanuraAccion,
  useDireccionPaso,
} from "../componentes/Pantalla";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import {
  CAMPOS_REVISAR,
  type EstadoRevisar,
  MAX_COLUMNAS,
  PASOS,
  type Paso,
  comparacionIncompleta,
  configuracionPendiente,
  enMarcha as tareaEnMarcha,
  estadoInicial,
  peticion,
  puedeAvanzar,
  puedeRevisar,
  rangoAlReves,
  reductor,
} from "../estado/revisar";
import { ErrorApi, apiConfiguracion, apiRevision } from "../servicios/api";
import {
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
  porConfirmar,
} from "../servicios/configuracion";
import { plural } from "../servicios/formato";
import { guardar, leerGuardado } from "../servicios/persistencia";
import type { ArchivoConfiguracion } from "../tipos/configuracion";
import PasoArchivoRevisar from "./PasoArchivoRevisar";
import PasoProblemas from "./PasoProblemas";
import PasoQueRevisar from "./PasoQueRevisar";

interface Props {
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
  onDescargaEnMarcha?: (enMarcha: boolean) => void;
}

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Suba el archivo que quiere comprobar antes de usarlo. No se le cambia nada.",
  2: "Confirme qué debe llevar cada columna. La aplicación propone lo que reconoce; usted decide.",
  3: "Vea qué celdas están mal y por qué, y descargue el resultado para corregirlas.",
};

export default function AsistenteRevisar({ asegurarSesion, onInicio, onDescargaEnMarcha }: Props) {
  const [estado, despachar] = useReducer(
    reductor,
    estadoInicial,
    (inicial) => ({ ...inicial, ...leerGuardado<EstadoRevisar>("revisar") }),
  );
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  useEffect(() => guardar("revisar", { ...estado, error: null }), [estado]);

  /** La sesión la gestiona la aplicación; aquí sólo se guarda para los pasos. */
  const asegurarYGuardar = useCallback(async () => {
    const identificador = await asegurarSesion();
    if (!estado.sesion) despachar({ tipo: "sesion", valor: identificador });
    return identificador;
  }, [asegurarSesion, estado.sesion]);

  // Cada archivo (u hoja) que llega trae sus columnas y qué se propone en cada una.
  const huellaArchivo = estado.archivo
    ? `${estado.archivo.nombre_mostrado}|${estado.archivo.hoja_activa ?? ""}|${estado.archivo.filas}`
    : "";
  const faltanColumnas = Boolean(estado.archivo) && !estado.propuestas;
  // Si falla, se dice y se ofrece reintentar: sin las columnas no se avanza.
  const [errorColumnas, setErrorColumnas] = useState<string | null>(null);
  const [intentoColumnas, setIntentoColumnas] = useState(0);
  useEffect(() => {
    if (!faltanColumnas || !estado.sesion) return;
    let vigente = true;
    setErrorColumnas(null);
    apiRevision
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

  // --- Configuración guardada --------------------------------------------
  const [leyendoConfiguracion, setLeyendoConfiguracion] = useState(false);
  // Mientras se prepara la descarga, como con la revisión en marcha.
  const [descargaEnMarcha, setDescargaEnMarcha] = useState(false);
  useAvisarEnMarcha(descargaEnMarcha, onDescargaEnMarcha);

  async function cargarConfiguracion(archivo: File) {
    setLeyendoConfiguracion(true);
    despachar({ tipo: "error", valor: null });
    try {
      const datos = await leerArchivoConfiguracion(archivo);
      const sesion = await asegurarYGuardar();
      const respuesta = await apiConfiguracion.resolver(sesion, "revisar", datos);
      // Se guarda pendiente: se empareja abajo, en cuanto se sabe qué columnas hay.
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

  const hayPendientes = configuracionPendiente(estado);
  const archivoConfiguracion = estado.configuracion?.archivo;
  const conColumnas = Boolean(estado.propuestas);
  useEffect(() => {
    if (!archivoConfiguracion || !hayPendientes || !estado.sesion || !conColumnas) return;
    let vigente = true;
    apiConfiguracion
      .resolver(estado.sesion, "revisar", archivoConfiguracion)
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

  // Con la revisión o una descarga en marcha, salir del paso las dejaría en el
  // servidor sin nadie que las espere.
  const enMarcha = tareaEnMarcha(estado) || descargaEnMarcha;

  const alcanzable = (paso: number) => {
    if (enMarcha) return paso === estado.paso;
    if (paso <= estado.paso) return true;
    for (let anterior = 1; anterior < paso; anterior += 1) {
      if (!puedeAvanzar(estado, anterior as Paso)) return false;
    }
    return true;
  };

  const solicitud = peticion(estado);
  const sinConfirmar = porConfirmar(estado.configuracion, CAMPOS_REVISAR).length;

  function pista(): string {
    if (estado.paso === 1) {
      if (!estado.archivo) return "Cargue el archivo para continuar";
      return errorColumnas ? "No se pudieron leer las columnas" : "Leyendo las columnas…";
    }
    if (hayPendientes) return "Falta aplicar la configuración";
    if (sinConfirmar > 0) {
      return `Confirme ${plural(sinConfirmar, "columna sugerida", "columnas sugeridas")}`;
    }
    if (solicitud.columnas.length > MAX_COLUMNAS) return `Como máximo ${MAX_COLUMNAS} columnas a la vez`;
    if (solicitud.columnas.some(rangoAlReves)) return "Corrija el rango de fechas";
    if (comparacionIncompleta(estado.comparacion)) return "Elija con qué comparar la CURP";
    return "Elija qué revisar en al menos una columna";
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
          campos={CAMPOS_REVISAR}
          onQuitar={() => despachar({ tipo: "quitarConfiguracion" })}
        />
      )}

      <RanuraAccion.Provider value={ranura}>
        <div key={estado.paso} className="paso" data-direccion={direccion}>
          <EncabezadoPaso
            titulo={PASOS.find((paso) => paso.numero === estado.paso)?.titulo ?? ""}
            descripcion={DESCRIPCIONES[estado.paso]}
            naturaleza={estado.paso === 3 ? "lectura" : undefined}
          />

          {estado.error && <AvisoError mensaje={estado.error} />}

          {estado.paso === 1 && (
            <>
              <PasoArchivoRevisar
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
                onArchivo={cargarConfiguracion}
                cargando={leyendoConfiguracion}
              />
            </>
          )}
          {estado.paso === 2 && (
            <PasoQueRevisar estado={estado} despachar={despachar} solicitud={solicitud} />
          )}
          {estado.paso === 3 && (
            <PasoProblemas
              estado={estado}
              despachar={despachar}
              onEnMarcha={setDescargaEnMarcha}
            />
          )}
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
        {((estado.paso === 1 && !puedeAvanzar(estado, 1)) ||
          (estado.paso === 2 && !puedeRevisar(estado))) && <PistaAccion>{pista()}</PistaAccion>}
        {estado.paso === 1 && (
          <Boton
            disabled={!puedeAvanzar(estado, 1)}
            onClick={() => despachar({ tipo: "paso", valor: 2 })}
          >
            Continuar
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
        {estado.paso === 2 && estado.resumen && (
          <Boton onClick={() => despachar({ tipo: "paso", valor: 3 })}>
            Ver los problemas
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}
