import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCallback, useEffect, useReducer, useState } from "react";

import AvisoError from "../componentes/AvisoError";
import Boton from "../componentes/Boton";
import { CargarConfiguracion, FranjaConfiguracion } from "../componentes/Configuracion";
import IndicadorPasos from "../componentes/IndicadorPasos";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import {
  BarraAcciones,
  EncabezadoPaso,
  PistaAccion,
  RanuraAccion,
  useDireccionPaso,
} from "../componentes/Pantalla";
import {
  CAMPOS_DUPLICADOS,
  type EstadoDuplicados,
  PASOS,
  type Paso,
  enMarcha as tareaEnMarcha,
  estadoInicial,
  puedeAvanzar,
  reductor,
} from "../estado/duplicados";
import { apiConfiguracion } from "../servicios/api";
import {
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
  exactasSinDecidir,
  porConfirmar,
} from "../servicios/configuracion";
import { plural } from "../servicios/formato";
import { guardar, leerGuardado } from "../servicios/persistencia";
import type { ArchivoConfiguracion } from "../tipos/configuracion";
import PasoArchivo from "./PasoArchivo";
import PasoColumnas from "./PasoColumnas";
import PasoResultado from "./PasoResultado";
import PasoSimilitud from "./PasoSimilitud";

interface Props {
  /** Avisa a la cabecera de si hay una descarga generada en marcha en el paso (en
   *  cola o generándose): mientras tanto, «Terminar y borrar» queda desactivado. */
  onDescargaEnMarcha?: (enMarcha: boolean) => void;
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
}

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Suba el archivo donde quiere buscar filas repetidas.",
  2: "Elija la columna que se compara por parecido y, si quiere, otra que deba coincidir exacta.",
  3: "Ajuste cuánto deben parecerse dos filas para considerarse posibles duplicados.",
  4: "Revise los grupos encontrados y descargue el archivo para decidir en Excel qué hacer con cada uno.",
};

export default function AsistenteDuplicados({
  asegurarSesion,
  onInicio,
  onDescargaEnMarcha,
}: Props) {
  const [estado, despachar] = useReducer(
    reductor,
    estadoInicial,
    (inicial) => leerGuardado<EstadoDuplicados>("duplicados") ?? inicial,
  );
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  useEffect(() => guardar("duplicados", { ...estado, error: null }), [estado]);

  /** La sesión la gestiona la aplicación; aquí sólo se guarda para los pasos. */
  const asegurarYGuardar = useCallback(async () => {
    const identificador = await asegurarSesion();
    if (!estado.sesion) despachar({ tipo: "sesion", valor: identificador });
    return identificador;
  }, [asegurarSesion, estado.sesion]);

  // --- Configuración guardada --------------------------------------------
  const [leyendoConfiguracion, setLeyendoConfiguracion] = useState(false);
  // Mientras se prepara la descarga del paso 4, como con la búsqueda en marcha.
  const [descargaEnMarcha, setDescargaEnMarcha] = useState(false);
  useAvisarEnMarcha(descargaEnMarcha, onDescargaEnMarcha);

  async function cargarConfiguracion(archivo: File) {
    setLeyendoConfiguracion(true);
    despachar({ tipo: "error", valor: null });
    try {
      const datos = await leerArchivoConfiguracion(archivo);
      const sesion = await asegurarYGuardar();
      const respuesta = await apiConfiguracion.resolver(sesion, "duplicados", datos);
      despachar({
        tipo: "configuracionCargada",
        valor: {
          nombre: respuesta.nombre ?? archivo.name.replace(/\.crucefuzzy\.json$|\.json$/i, ""),
          archivo: datos as ArchivoConfiguracion,
          columnas: [],
          confirmadas: [],
        },
        opciones: respuesta.opciones,
      });
      despachar({ tipo: "configuracionResuelta", columnas: respuesta.columnas });
    } catch (error) {
      despachar({ tipo: "error", valor: mensajeConfiguracion(error) });
    } finally {
      setLeyendoConfiguracion(false);
    }
  }

  // Cada archivo (u hoja) que llega se empareja con la configuración en uso.
  const huellaArchivo = estado.archivo
    ? `${estado.archivo.nombre_mostrado}|${estado.archivo.hoja_activa ?? ""}`
    : "";
  const hayPendientes = Boolean(
    estado.configuracion?.columnas.some((c) => c.estado === "pendiente"),
  );
  const archivoConfiguracion = estado.configuracion?.archivo;
  useEffect(() => {
    if (!archivoConfiguracion || !hayPendientes || !estado.sesion || !huellaArchivo) return;
    let vigente = true;
    apiConfiguracion
      .resolver(estado.sesion, "duplicados", archivoConfiguracion)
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
  }, [huellaArchivo, hayPendientes, archivoConfiguracion, estado.sesion]);

  const alcanzable = (paso: number) => {
    // Con la búsqueda en marcha, ir a otro paso y cambiar algo la dejaría
    // corriendo en el servidor sin nadie que la espere: se cancela antes.
    if (enMarcha) return paso === estado.paso;
    if (paso <= estado.paso) return true;
    for (let anterior = 1; anterior < paso; anterior += 1) {
      if (!puedeAvanzar(estado, anterior as Paso)) return false;
    }
    return true;
  };

  const titulo = PASOS.find((paso) => paso.numero === estado.paso)?.titulo ?? "";
  // Mientras la búsqueda corre, salir del paso la dejaría huérfana: se cancela
  // desde el propio paso, con su botón.
  const enMarcha = tareaEnMarcha(estado) || descargaEnMarcha;
  const sinConfirmar = porConfirmar(estado.configuracion, CAMPOS_DUPLICADOS).length;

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
          campos={CAMPOS_DUPLICADOS}
          onQuitar={() => despachar({ tipo: "quitarConfiguracion" })}
        />
      )}

      <RanuraAccion.Provider value={ranura}>
        <div key={estado.paso} className="paso" data-direccion={direccion}>
          <EncabezadoPaso
            titulo={titulo}
            descripcion={DESCRIPCIONES[estado.paso]}
            naturaleza={estado.paso === 4 ? "lectura" : undefined}
          />

          {estado.error && <AvisoError mensaje={estado.error} />}

          {estado.paso === 1 && (
            <>
              <PasoArchivo
                estado={estado}
                despachar={despachar}
                asegurarSesion={asegurarYGuardar}
              />
              <CargarConfiguracion
                onArchivo={cargarConfiguracion}
                cargando={leyendoConfiguracion}
              />
            </>
          )}
          {estado.paso === 2 && <PasoColumnas estado={estado} despachar={despachar} />}
          {estado.paso === 3 && <PasoSimilitud estado={estado} despachar={despachar} />}
          {estado.paso === 4 && (
            <PasoResultado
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
          <PistaAccion>
            {estado.paso === 1
              ? "Cargue el archivo para continuar"
              : sinConfirmar > 0
                ? `Confirme ${plural(sinConfirmar, "columna sugerida", "columnas sugeridas")}`
                : estado.columna &&
                    exactasSinDecidir(estado.configuracion, CAMPOS_DUPLICADOS).length > 0
                  ? "Elija otra columna exacta, o siga sin ella"
                  : "Elija la columna a comparar"}
          </PistaAccion>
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
        {estado.paso === 3 && estado.resumen && (
          <Boton tono="secundario" onClick={() => despachar({ tipo: "paso", valor: 4 })}>
            Ver el resultado
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}
