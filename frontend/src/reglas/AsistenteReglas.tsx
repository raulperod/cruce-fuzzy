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
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import {
  AVISO_DESCARTAR_REGLAS,
  CAMPOS_REGLAS,
  type EstadoReglas,
  PASOS,
  type Paso,
  estadoInicial,
  puedeAvanzar,
  reductor,
} from "../estado/reglas";
import { ErrorApi, apiConfiguracion, apiReglas } from "../servicios/api";
import {
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
  porConfirmar,
} from "../servicios/configuracion";
import { plural } from "../servicios/formato";
import { guardar, leerGuardado } from "../servicios/persistencia";
import type { ArchivoConfiguracion } from "../tipos/configuracion";
import PasoArchivoReglas from "./PasoArchivoReglas";
import PasoReglas from "./PasoReglas";
import PasoResultadoReglas from "./PasoResultadoReglas";

interface Props {
  /** Avisa a la cabecera de si hay una descarga generada en marcha en el paso (en
   *  cola o generándose): mientras tanto, «Terminar y borrar» queda desactivado. */
  onDescargaEnMarcha?: (enMarcha: boolean) => void;
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
}

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Suba el archivo al que quiere ponerle reglas de captura. Se descarga una copia; el suyo no se toca.",
  2: "Elija qué se puede escribir en cada columna y cuándo se puede llenar. Las reglas se revisan solas.",
  3: "Revise el resumen, proteja la hoja si quiere y descargue el archivo con las reglas puestas.",
};

export default function AsistenteReglas({ asegurarSesion, onInicio, onDescargaEnMarcha }: Props) {
  const [estado, despachar] = useReducer(
    reductor,
    estadoInicial,
    (inicial) => leerGuardado<EstadoReglas>("reglas") ?? inicial,
  );
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  // La contraseña no está en el estado: lo guardado son sólo nombres de
  // columnas, reglas y la casilla de proteger.
  useEffect(() => guardar("reglas", { ...estado, error: null, falloRevision: null }), [estado]);

  /** La sesión la gestiona la aplicación; aquí sólo se guarda para los pasos. */
  const asegurarYGuardar = useCallback(async () => {
    const identificador = await asegurarSesion();
    if (!estado.sesion) despachar({ tipo: "sesion", valor: identificador });
    return identificador;
  }, [asegurarSesion, estado.sesion]);

  // Mientras se prepara la descarga del paso 3, salir del paso la dejaría
  // huérfana en el servidor: lo avisa el paso y aquí se bloquea la barra.
  const [descargaEnMarcha, setDescargaEnMarcha] = useState(false);
  useAvisarEnMarcha(descargaEnMarcha, onDescargaEnMarcha);
  const enMarcha = descargaEnMarcha;

  // Cada archivo (u hoja) que llega trae sus columnas.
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
    apiReglas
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
  // Cargar una configuración cambia las reglas: con reglas escritas, se
  // pregunta antes, como cualquier otro cambio.
  const [configuracionAConfirmar, setConfiguracionAConfirmar] = useState<File | null>(null);

  function pedirConfiguracion(archivo: File) {
    if (estado.reglas.length > 0) setConfiguracionAConfirmar(archivo);
    else cargarConfiguracion(archivo);
  }

  async function cargarConfiguracion(archivo: File) {
    setLeyendoConfiguracion(true);
    despachar({ tipo: "error", valor: null });
    try {
      const datos = await leerArchivoConfiguracion(archivo);
      const sesion = await asegurarYGuardar();
      const respuesta = await apiConfiguracion.resolver(sesion, "reglas", datos);
      // Se guarda pendiente: se empareja abajo, en cuanto se sabe qué columnas
      // tiene el archivo.
      despachar({
        tipo: "configuracionCargada",
        valor: {
          nombre: respuesta.nombre ?? archivo.name.replace(/\.crucefuzzy\.json$|\.json$/i, ""),
          archivo: datos as ArchivoConfiguracion,
          columnas: respuesta.columnas,
          confirmadas: [],
        },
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
      .resolver(estado.sesion, "reglas", archivoConfiguracion)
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

  const alcanzable = (paso: number) => {
    if (enMarcha) return paso === estado.paso;
    if (paso <= estado.paso) return true;
    for (let anterior = 1; anterior < paso; anterior += 1) {
      if (!puedeAvanzar(estado, anterior as Paso)) return false;
    }
    return true;
  };

  const titulo = PASOS.find((paso) => paso.numero === estado.paso)?.titulo ?? "";
  const sinConfirmar = porConfirmar(estado.configuracion, CAMPOS_REGLAS).length;

  function pista(): string | null {
    if (estado.paso === 1) {
      if (!estado.archivo) return "Cargue el archivo para continuar";
      if (estado.columnas && estado.columnas.length === 0) return "El archivo no tiene columnas";
      return errorColumnas ? "No se pudieron leer las columnas" : "Leyendo las columnas…";
    }
    if (estado.reglas.length === 0) return "Agregue al menos una regla";
    if (sinConfirmar > 0) {
      return `Confirme ${plural(sinConfirmar, "columna sugerida", "columnas sugeridas")}`;
    }
    if (estado.errorRevision) return "Corrija el error de las reglas para continuar";
    if (estado.falloRevision) return "No se pudieron revisar las reglas: vuelva a intentarlo";
    return "Revisando las reglas…";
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
          campos={CAMPOS_REGLAS}
          onQuitar={() => despachar({ tipo: "quitarConfiguracion" })}
        />
      )}

      <Dialogo
        abierto={configuracionAConfirmar !== null}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo="¿Cambiar las reglas?"
        textoConfirmar="Cambiar"
        onCancelar={() => setConfiguracionAConfirmar(null)}
        onConfirmar={() => {
          if (configuracionAConfirmar) cargarConfiguracion(configuracionAConfirmar);
          setConfiguracionAConfirmar(null);
        }}
      >
        {AVISO_DESCARTAR_REGLAS}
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
              <PasoArchivoReglas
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
            <PasoReglas
              estado={estado}
              despachar={despachar}
              onCargarConfiguracion={pedirConfiguracion}
              leyendoConfiguracion={leyendoConfiguracion}
            />
          )}
          {estado.paso === 3 && (
            <PasoResultadoReglas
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
