import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import AvisoError from "../componentes/AvisoError";
import { CargarConfiguracion, FranjaConfiguracion } from "../componentes/Configuracion";
import Boton from "../componentes/Boton";
import Dialogo from "../componentes/Dialogo";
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
  configuracionVigente,
  pendientesDeConfirmar,
  type Accion,
  type EstadoAsistente,
  PASOS,
  type Paso,
  enMarcha,
  estadoInicial,
  faltaUnaExacta,
  puedeAvanzar,
  reductor,
} from "../estado/asistente";
import { guardar, leerGuardado } from "../servicios/persistencia";
import Paso1Carga from "./Paso1Carga";
import Paso2Columnas from "./Paso2Columnas";
import Paso3Similitud from "./Paso3Similitud";
import Paso4Salida from "./Paso4Salida";
import { CAMPOS_CRUCE } from "../estado/asistente";
import { apiConfiguracion } from "../servicios/api";
import {
  exactasSinDecidir,
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
} from "../servicios/configuracion";
import { faltanColumnas } from "../servicios/datosCruce";
import { plural } from "../servicios/formato";
import type { ArchivoConfiguracion } from "../tipos/configuracion";

interface Props {
  /** Avisa a la cabecera de si hay una descarga generada en marcha en el paso (en
   *  cola o generándose): mientras tanto, «Terminar y borrar» queda desactivado. */
  onDescargaEnMarcha?: (enMarcha: boolean) => void;
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
}

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Suba los dos archivos que quiere cruzar.",
  2: "Elija qué se va a comparar de cada archivo.",
  3: "Ajuste cuánto deben parecerse los valores para considerarse un cruce.",
  4: "Compruebe si el cruce salió bien, elija las columnas del archivo y descárguelo.",
};

export default function AsistenteCruce({
  asegurarSesion,
  onInicio,
  onDescargaEnMarcha,
}: Props) {
  const [estado, despachar] = useReducer(
    reductor,
    estadoInicial,
    // Sobre el inicial: lo guardado por una versión anterior no trae los campos nuevos.
    (inicial) => ({ ...inicial, ...leerGuardado<EstadoAsistente>("cruce") }),
  );
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  useEffect(() => guardar("cruce", { ...estado, error: null }), [estado]);

  // --- Configuración guardada --------------------------------------------
  const [leyendoConfiguracion, setLeyendoConfiguracion] = useState(false);
  // Mientras se prepara una descarga del paso 4, como con el cruce en marcha.
  const [descargaEnMarcha, setDescargaEnMarcha] = useState(false);
  useAvisarEnMarcha(descargaEnMarcha, onDescargaEnMarcha);

  // Lo que espera a que se confirme que se pierden las decisiones tomadas a mano. Una
  // lista: «Seguir sin columna exacta» quita la de los dos archivos a la vez.
  const [porDescartar, setPorDescartar] = useState<(() => void)[]>([]);
  const hayDecisiones = useRef(false);
  hayDecisiones.current = estado.decisiones.length > 0;
  /** Hace algo que descarta el resultado; si hay decisiones, pregunta antes. */
  const descartando = useCallback((hacer: () => void) => {
    if (hayDecisiones.current) setPorDescartar((espera) => [...espera, hacer]);
    else hacer();
  }, []);
  // Siempre la misma función, como `despachar`: el paso 2 pide el perfil de la columna en
  // un efecto que depende de ella, y con una nueva en cada dibujo lo pediría sin parar.
  const despacharColumnas = useCallback(
    (accion: Accion) => {
      if (["columna", "columnaExacta", "unir", "otrosDatos"].includes(accion.tipo)) {
        descartando(() => despachar(accion));
      } else despachar(accion);
    },
    [descartando],
  );

  async function cargarConfiguracion(archivo: File) {
    setLeyendoConfiguracion(true);
    despachar({ tipo: "error", valor: null });
    try {
      const datos = await leerArchivoConfiguracion(archivo);
      const sesion = await asegurarYGuardar();
      const respuesta = await apiConfiguracion.resolver(sesion, "cruce", datos);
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

  // Cada archivo que llega se empareja con la configuración en uso.
  const huellaArchivos = [estado.archivos.a, estado.archivos.b]
    .map((info) => (info ? `${info.nombre_mostrado}|${info.hoja_activa ?? ""}` : ""))
    .join("·");
  const hayPendientes = Boolean(
    estado.configuracion?.columnas.some((c) => c.estado === "pendiente"),
  );
  const archivoConfiguracion = estado.configuracion?.archivo;
  useEffect(() => {
    if (!archivoConfiguracion || !hayPendientes || !estado.sesion) return;
    let vigente = true;
    apiConfiguracion
      .resolver(estado.sesion, "cruce", archivoConfiguracion)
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

  /** La sesión la gestiona la aplicación; aquí sólo se guarda para los pasos. */
  const asegurarYGuardar = useCallback(async () => {
    const identificador = await asegurarSesion();
    if (!estado.sesion) despachar({ tipo: "sesion", valor: identificador });
    return identificador;
  }, [asegurarSesion, estado.sesion]);

  const alcanzable = (paso: number) => {
    // Con el cruce en marcha, ir a otro paso y cambiar algo lo dejaría
    // corriendo en el servidor sin nadie que lo espere: se cancela antes.
    if (cruceEnMarcha) return paso === estado.paso;
    if (paso <= estado.paso) return true;
    for (let anterior = 1; anterior < paso; anterior += 1) {
      if (!puedeAvanzar(estado, anterior as Paso)) return false;
    }
    return true;
  };

  const titulo = PASOS.find((paso) => paso.numero === estado.paso)?.titulo ?? "";
  // Mientras el cruce corre, salir del paso lo dejaría huérfano: se cancela
  // desde el propio paso, con su botón.
  const cruceEnMarcha = enMarcha(estado) || descargaEnMarcha;

  return (
    <>
      <div className="mb-8">
        <IndicadorPasos
          actual={estado.paso}
          onIr={(paso) => despachar({ tipo: "paso", valor: paso as Paso })}
          alcanzable={alcanzable}
        />
      </div>

      {estado.configuracion && (
        <FranjaConfiguracion
          enUso={configuracionVigente(estado) ?? estado.configuracion}
          campos={CAMPOS_CRUCE}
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
            <Paso1Carga
              estado={estado}
              despachar={despachar}
              asegurarSesion={asegurarYGuardar}
              descartando={descartando}
            />
            <CargarConfiguracion
              onArchivo={(archivo) => descartando(() => void cargarConfiguracion(archivo))}
              cargando={leyendoConfiguracion}
            />
          </>
        )}
        {estado.paso === 2 && <Paso2Columnas estado={estado} despachar={despacharColumnas} />}
        {estado.paso === 3 && (
          <Paso3Similitud estado={estado} despachar={despachar} descartando={descartando} />
        )}
        {estado.paso === 4 && (
          <Paso4Salida
            estado={estado}
            despachar={despachar}
            onEnMarcha={setDescargaEnMarcha}
          />
        )}
      </div>
      </RanuraAccion.Provider>

      <Dialogo
        abierto={porDescartar.length > 0}
        destructivo
        titulo={`¿Descartar ${plural(estado.decisiones.length, "decisión tomada", "decisiones tomadas")} a mano?`}
        textoConfirmar="Descartar y continuar"
        onCancelar={() => setPorDescartar([])}
        onConfirmar={() => {
          porDescartar.forEach((hacer) => hacer());
          setPorDescartar([]);
        }}
      >
        Las filas que revisó a mano son de este resultado, y al continuar se descarta. Si lo
        necesita, descárguelo antes.
      </Dialogo>

      <BarraAcciones
        ranura={setRanura}
        atras={
          <Boton
            tono="sutil"
            icono={<ChevronLeft size={17} />}
            disabled={cruceEnMarcha}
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
              ? "Cargue los dos archivos para continuar"
              : pendientesDeConfirmar(estado).length > 0
                ? `Confirme ${plural(pendientesDeConfirmar(estado).length, "columna sugerida", "columnas sugeridas")}`
                : estado.columnas.a &&
                    estado.columnas.b &&
                    exactasSinDecidir(estado.configuracion, CAMPOS_CRUCE).length > 0
                  ? "Elija otra columna exacta, o siga sin ella"
                  : estado.columnas.a && estado.columnas.b && faltaUnaExacta(estado)
                    ? "Elija la columna exacta en los dos archivos, o en ninguno"
                    : estado.columnas.a && estado.columnas.b && faltanColumnas(estado)
                      ? "Elija las columnas que faltan, o quítelas"
                      : "Elija una columna de cada archivo"}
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
          <Boton onClick={() => despachar({ tipo: "paso", valor: 4 })}>
            Ver el resultado
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}

