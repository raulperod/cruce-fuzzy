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
  CAMPOS_COMPARAR,
  type EstadoComparar,
  PASOS,
  type Paso,
  enMarcha as tareaEnMarcha,
  estadoInicial,
  puedeAvanzar,
  reductor,
} from "../estado/comparar";
import { ErrorApi, apiComparacion, apiConfiguracion } from "../servicios/api";
import {
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
} from "../servicios/configuracion";
import { guardar, leerGuardado } from "../servicios/persistencia";
import type { ArchivoConfiguracion } from "../tipos/configuracion";
import PasoArchivos from "./PasoArchivos";
import PasoClave from "./PasoClave";
import PasoDiferencias from "./PasoDiferencias";

interface Props {
  /** Avisa a la cabecera de si hay una descarga generada en marcha en el paso (en
   *  cola o generándose): mientras tanto, «Terminar y borrar» queda desactivado. */
  onDescargaEnMarcha?: (enMarcha: boolean) => void;
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
}

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Suba la versión original y la nueva del mismo archivo.",
  2: "Elija la columna que identifica cada fila en las dos versiones y qué columnas se comparan.",
  3: "Revise qué cambió y descargue el informe o la versión nueva marcada en color.",
};

export default function AsistenteComparar({
  asegurarSesion,
  onInicio,
  onDescargaEnMarcha,
}: Props) {
  const [estado, despachar] = useReducer(
    reductor,
    estadoInicial,
    (inicial) => leerGuardado<EstadoComparar>("comparar") ?? inicial,
  );
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  useEffect(() => guardar("comparar", { ...estado, error: null }), [estado]);

  /** La sesión la gestiona la aplicación; aquí sólo se guarda para los pasos. */
  const asegurarYGuardar = useCallback(async () => {
    const identificador = await asegurarSesion();
    if (!estado.sesion) despachar({ tipo: "sesion", valor: identificador });
    return identificador;
  }, [asegurarSesion, estado.sesion]);

  // Con las dos versiones cargadas, qué columnas tienen en común y qué clave
  // se propone. Se pide otra vez cuando cambia un archivo o su hoja.
  const huellaArchivos = [estado.archivos.a, estado.archivos.b]
    .map((info) => (info ? `${info.nombre_mostrado}|${info.hoja_activa ?? ""}` : ""))
    .join("·");
  const hayDos = Boolean(estado.archivos.a && estado.archivos.b);
  const faltanColumnas = hayDos && !estado.columnas;
  useEffect(() => {
    if (!faltanColumnas || !estado.sesion) return;
    let vigente = true;
    apiComparacion
      .columnas(estado.sesion)
      .then((columnas) => {
        if (vigente) despachar({ tipo: "columnas", valor: columnas });
      })
      .catch((error) => {
        if (vigente) {
          despachar({
            tipo: "error",
            valor:
              error instanceof ErrorApi ? error.message : "No se pudieron leer las columnas.",
          });
        }
      });
    return () => {
      vigente = false;
    };
  }, [faltanColumnas, huellaArchivos, estado.sesion]);

  // --- Configuración guardada --------------------------------------------
  const [leyendoConfiguracion, setLeyendoConfiguracion] = useState(false);

  async function cargarConfiguracion(archivo: File) {
    setLeyendoConfiguracion(true);
    despachar({ tipo: "error", valor: null });
    try {
      const datos = await leerArchivoConfiguracion(archivo);
      const sesion = await asegurarYGuardar();
      const respuesta = await apiConfiguracion.resolver(sesion, "comparar", datos);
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

  // Cada versión que llega se empareja con la configuración en uso.
  const hayPendientes = Boolean(
    estado.configuracion?.columnas.some((c) => c.estado === "pendiente"),
  );
  const archivoConfiguracion = estado.configuracion?.archivo;
  useEffect(() => {
    if (!archivoConfiguracion || !hayPendientes || !estado.sesion) return;
    let vigente = true;
    apiConfiguracion
      .resolver(estado.sesion, "comparar", archivoConfiguracion)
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
  }, [huellaArchivos, hayPendientes, archivoConfiguracion, estado.sesion]);

  // Mientras la comparación corre, salir del paso la dejaría corriendo en el
  // servidor sin nadie que la espere: se cancela desde el propio paso.
  // La copia marcada también va en segundo plano: mientras corre, lo mismo.
  const [marcadoEnMarcha, setMarcadoEnMarcha] = useState(false);
  useAvisarEnMarcha(marcadoEnMarcha, onDescargaEnMarcha);
  const enMarcha = tareaEnMarcha(estado) || marcadoEnMarcha;

  const alcanzable = (paso: number) => {
    if (enMarcha) return paso === estado.paso;
    if (paso <= estado.paso) return true;
    for (let anterior = 1; anterior < paso; anterior += 1) {
      if (!puedeAvanzar(estado, anterior as Paso)) return false;
    }
    return true;
  };

  const titulo = PASOS.find((paso) => paso.numero === estado.paso)?.titulo ?? "";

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
          campos={CAMPOS_COMPARAR}
          onQuitar={() => despachar({ tipo: "quitarConfiguracion" })}
        />
      )}

      <RanuraAccion.Provider value={ranura}>
        <div key={estado.paso} className="paso" data-direccion={direccion}>
          <EncabezadoPaso
            titulo={titulo}
            descripcion={DESCRIPCIONES[estado.paso]}
            naturaleza={estado.paso === 3 ? "lectura" : undefined}
            textoLectura="Sólo lectura: los archivos que subió no se modifican"
          />

          {estado.error && <AvisoError mensaje={estado.error} />}

          {estado.paso === 1 && (
            <>
              <PasoArchivos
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
          {estado.paso === 2 && <PasoClave estado={estado} despachar={despachar} />}
          {estado.paso === 3 && (
            <PasoDiferencias
              estado={estado}
              despachar={despachar}
              onEnMarcha={setMarcadoEnMarcha}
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
        {estado.paso === 1 && !puedeAvanzar(estado, 1) && (
          <PistaAccion>Cargue las dos versiones para continuar</PistaAccion>
        )}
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
          <Boton tono="secundario" onClick={() => despachar({ tipo: "paso", valor: 3 })}>
            Ver las diferencias
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}
