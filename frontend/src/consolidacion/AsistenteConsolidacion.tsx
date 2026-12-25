import { Calculator, ChevronLeft, ChevronRight, ListChecks, X } from "lucide-react";
import { useEffect, useReducer, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoError from "../componentes/AvisoError";
import Boton from "../componentes/Boton";
import BotonIcono from "../componentes/BotonIcono";
import IndicadorPasos from "../componentes/IndicadorPasos";
import {
  BarraAcciones,
  EncabezadoPaso,
  PistaAccion,
  RanuraAccion,
  useDireccionPaso,
} from "../componentes/Pantalla";
import {
  type EstadoConsolidar,
  PASOS_CONSOLIDACION,
  type PasoConsolidacion,
  estadoInicialConsolidar,
  puedeAvanzarConsolidar,
  reductorConsolidar,
} from "../estado/consolidacion";
import { ErrorApi, apiConsolidacion } from "../servicios/api";
import { guardar, leerGuardado } from "../servicios/persistencia";
import DescargaBase from "./DescargaBase";
import PasoAportaciones from "./PasoAportaciones";
import PasoBase from "./PasoBase";
import PasoColumnas from "./PasoColumnas";
import PasoInforme from "./PasoInforme";
import { CargarConfiguracion, FranjaConfiguracion } from "../componentes/Configuracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import { CAMPOS_CONSOLIDAR } from "../estado/consolidacion";
import { apiConfiguracion } from "../servicios/api";
import {
  leerArchivoConfiguracion,
  mensajeConfiguracion,
  mensajeResolverConfiguracion,
  porConfirmar,
} from "../servicios/configuracion";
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

const DESCRIPCIONES: Record<PasoConsolidacion, string> = {
  1: "Cargue el archivo que reparte para que lo llenen.",
  2: "Cargue uno o varios de los archivos que le devolvieron.",
  3: "Indique cómo se emparejan las filas y qué columnas se actualizan.",
  4: "Revise cambio por cambio y aplique sólo lo que quiera. Su archivo original no se modifica.",
};

export default function AsistenteConsolidacion({
  asegurarSesion,
  onInicio,
  onDescargaEnMarcha,
}: Props) {
  const [estado, despachar] = useReducer(
    reductorConsolidar,
    estadoInicialConsolidar,
    (inicial) => leerGuardado<EstadoConsolidar>("consolidar") ?? inicial,
  );
  const [calculando, setCalculando] = useState(false);
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  useEffect(() => guardar("consolidar", { ...estado, error: null }), [estado]);

  /** `conservarDecisiones`: tras deshacer, el informe es el mismo y las
   *  exclusiones y conflictos ya elegidos se mantienen. */
  async function calcular(conservarDecisiones = false) {
    setCalculando(true);
    despachar({ tipo: "error", valor: null });
    try {
      const sesion = await asegurarSesion();
      const resumen = await apiConsolidacion.calcularInforme(sesion, {
        columna_clave_base: estado.claveBase!,
        columna_clave_aportacion: estado.claveAportacion!,
        parejas: estado.parejas.filter((pareja) => pareja.destino && pareja.origen),
        opciones_clave: estado.opcionesClave,
        permitir_borrado: estado.permitirBorrado,
        aplicar_a_clave_repetida_base: estado.aplicarClaveRepetidaBase,
      });
      despachar({ tipo: "resumen", valor: resumen, conservarDecisiones });
    } catch (error) {
      despachar({
        tipo: "error",
        valor:
          error instanceof ErrorApi ? error.message : "No se pudieron calcular los cambios.",
      });
    } finally {
      setCalculando(false);
    }
  }

  // Mientras se separa o se prepara la descarga (paso 4, tras aplicar), salir
  // del paso dejaría la tarea corriendo en el servidor sin nadie que la
  // espere: la barra se bloquea.
  const [separando, setSeparando] = useState(false);
  const [bajandoBase, setBajandoBase] = useState(false);
  useAvisarEnMarcha(separando || bajandoBase, onDescargaEnMarcha);

  const alcanzable = (paso: number) => {
    if (separando) return paso === estado.paso;
    // Con una ronda recién aplicada, sus devueltos ya no existen: a los pasos 2
    // y 3 se vuelve con «Cargar más archivos devueltos», que empieza otra ronda.
    if (estado.ultimaAplicacion && (paso === 2 || paso === 3)) return false;
    if (paso <= estado.paso) return true;
    for (let anterior = 1; anterior < paso; anterior += 1) {
      if (!puedeAvanzarConsolidar(estado, anterior as PasoConsolidacion)) return false;
    }
    return true;
  };

  const parejasCompletas = estado.parejas.filter((p) => p.destino && p.origen).length;
  // Tras aplicar, el paso 4 ya no es «revisar»: el título dice lo que pasó.
  const aplicado = estado.paso === 4 && estado.ultimaAplicacion;
  const titulo = aplicado
    ? "Cambios aplicados"
    : (PASOS_CONSOLIDACION.find((paso) => paso.numero === estado.paso)?.titulo ?? "");
  const descripcion = aplicado
    ? "Descargue la copia actualizada, sepárela en varios archivos o siga con más archivos devueltos."
    : DESCRIPCIONES[estado.paso];
  // Qué falta para poder calcular, dicho junto al botón desactivado.
  // --- Configuración guardada --------------------------------------------
  const [leyendoConfiguracion, setLeyendoConfiguracion] = useState(false);

  async function cargarConfiguracion(archivo: File) {
    setLeyendoConfiguracion(true);
    despachar({ tipo: "error", valor: null });
    try {
      const datos = await leerArchivoConfiguracion(archivo);
      const respuesta = await apiConfiguracion.resolver(
        await asegurarSesion(),
        "consolidar",
        datos,
      );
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
  const huellaArchivos = [estado.base, ...estado.aportaciones]
    .map((info) => (info ? `${info.ranura}|${info.hoja_activa ?? ""}` : ""))
    .join("·");
  const hayPendientes = Boolean(
    estado.configuracion?.columnas.some((c) => c.estado === "pendiente"),
  );
  const archivoConfiguracion = estado.configuracion?.archivo;
  useEffect(() => {
    if (!archivoConfiguracion || !hayPendientes || !estado.base) return;
    let vigente = true;
    asegurarSesion()
      .then((sesion) => apiConfiguracion.resolver(sesion, "consolidar", archivoConfiguracion))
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
  }, [huellaArchivos, hayPendientes, archivoConfiguracion, estado.base, asegurarSesion]);

  const sugeridasSinConfirmar = porConfirmar(estado.configuracion, CAMPOS_CONSOLIDAR).length;
  const faltaParaCalcular = sugeridasSinConfirmar > 0
    ? `Confirme ${plural(sugeridasSinConfirmar, "columna sugerida", "columnas sugeridas")}`
    : !estado.claveBase
    ? "Elija la columna que identifica cada fila"
    : !estado.claveAportacion
      ? "Elija la columna clave de los archivos devueltos"
      : estado.parejas.length === 0
        ? "Marque al menos una columna para actualizar"
        : parejasCompletas < estado.parejas.length
          ? "Elija de qué columna se toma cada dato marcado"
          : null;
  // Los cambios calculados siguen valiendo: cualquier ajuste los habría descartado.
  const hayInforme = Boolean(estado.resumen);
  const hayDecisiones = estado.exclusiones.size > 0 || Object.keys(estado.conflictos).length > 0;

  return (
    <>
      <div className="mb-8">
        <IndicadorPasos
          actual={estado.paso}
          pasos={
            estado.ultimaAplicacion
              ? PASOS_CONSOLIDACION.map((paso) =>
                  paso.numero === 4 ? { ...paso, titulo: "Aplicado" } : paso,
                )
              : PASOS_CONSOLIDACION
          }
          onIr={(paso) => despachar({ tipo: "paso", valor: paso as PasoConsolidacion })}
          alcanzable={alcanzable}
          actualHecho={Boolean(estado.ultimaAplicacion)}
        />
      </div>

      {estado.configuracion && (
        <FranjaConfiguracion
          enUso={estado.configuracion}
          campos={CAMPOS_CONSOLIDAR}
          onQuitar={() => despachar({ tipo: "quitarConfiguracion" })}
        />
      )}

      <RanuraAccion.Provider value={ranura}>
      <div key={estado.paso} className="paso" data-direccion={direccion}>
      <EncabezadoPaso
        titulo={titulo}
        descripcion={descripcion}
        naturaleza={estado.paso === 4 ? "escritura" : undefined}
      />

      {estado.error && <AvisoError mensaje={estado.error} />}

      {(estado.paso === 2 || estado.paso === 3) &&
        Object.entries(estado.fallasCarga ?? {}).map(([archivo, mensaje]) => (
          <div key={archivo} className="desplegar mb-5">
            <Alerta tono="error" titulo={`No se pudo cargar ${archivo}`}>
              <div className="flex items-start justify-between gap-3">
                <p>{mensaje}</p>
                <BotonIcono
                  tono="cerrar"
                  etiqueta={`Cerrar el aviso de ${archivo}`}
                  icono={<X size={16} />}
                  onClick={() => despachar({ tipo: "fallaCarga", archivo, mensaje: null })}
                />
              </div>
            </Alerta>
          </div>
        ))}

      {estado.paso === 1 && (
        <>
          <PasoBase estado={estado} despachar={despachar} asegurarSesion={asegurarSesion} />
          <CargarConfiguracion onArchivo={cargarConfiguracion} cargando={leyendoConfiguracion} />
        </>
      )}
      {estado.paso === 2 && (
        <PasoAportaciones
          estado={estado}
          despachar={despachar}
          asegurarSesion={asegurarSesion}
        />
      )}
      {estado.paso === 3 && <PasoColumnas estado={estado} despachar={despachar} />}
      {estado.paso === 4 && (
        <PasoInforme
          estado={estado}
          despachar={despachar}
          asegurarSesion={asegurarSesion}
          onRecalcular={() => calcular(true)}
          onEnMarcha={setSeparando}
        />
      )}
      </div>
      {/* Fuera del paso, para que cambiar de paso no abandone una descarga en marcha. */}
      <DescargaBase
        visible={estado.version > 0 && !aplicado}
        despachar={despachar}
        asegurarSesion={asegurarSesion}
        onEnMarcha={setBajandoBase}
      />
      </RanuraAccion.Provider>

      <BarraAcciones
        ranura={setRanura}
        atras={
          <Boton
            tono="sutil"
            icono={<ChevronLeft size={17} />}
            disabled={Boolean(estado.ultimaAplicacion) || separando}
            onClick={() =>
              estado.paso === 1
                ? onInicio()
                : despachar({ tipo: "paso", valor: (estado.paso - 1) as PasoConsolidacion })
            }
          >
            Atrás
          </Boton>
        }
      >

        {estado.ultimaAplicacion && (
          // «Atrás» queda desactivado: los devueltos de esa ronda ya se
          // aplicaron. Se dice por qué y cuál es la salida.
          <PistaAccion>Ya aplicado: para corregir algo, use «Deshacer» arriba</PistaAccion>
        )}
        {estado.paso < 3 && !puedeAvanzarConsolidar(estado, estado.paso) && (
          <PistaAccion>
            {estado.paso === 1
              ? "Cargue el archivo base para continuar"
              : "Cargue al menos un archivo devuelto"}
          </PistaAccion>
        )}
        {estado.paso < 3 && (
          <Boton
            disabled={!puedeAvanzarConsolidar(estado, estado.paso)}
            onClick={() =>
              despachar({ tipo: "paso", valor: (estado.paso + 1) as PasoConsolidacion })
            }
          >
            Continuar
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}

        {estado.paso === 3 && faltaParaCalcular && <PistaAccion>{faltaParaCalcular}</PistaAccion>}
        {estado.paso === 3 && hayInforme && hayDecisiones && (
          <PistaAccion>Calcular otra vez borra lo que marcó o decidió</PistaAccion>
        )}
        {estado.paso === 3 && (
          <Boton
            tono={hayInforme ? "secundario" : "primario"}
            onClick={() => calcular()}
            cargando={calculando}
            icono={<Calculator size={15} />}
            disabled={faltaParaCalcular !== null}
          >
            Calcular los cambios
          </Boton>
        )}
        {estado.paso === 3 && hayInforme && (
          <Boton
            onClick={() => despachar({ tipo: "paso", valor: 4 })}
            disabled={calculando}
            icono={<ListChecks size={15} />}
          >
            Ver el informe
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}
