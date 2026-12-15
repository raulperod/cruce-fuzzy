import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCallback, useEffect, useReducer, useState } from "react";

import AvisoError from "../componentes/AvisoError";
import Boton from "../componentes/Boton";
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
  type EstadoUnir,
  PASOS,
  type Paso,
  enMarcha as tareaEnMarcha,
  estadoInicial,
  puedeAvanzar,
  reductor,
} from "../estado/unir";
import { ErrorApi, apiUnion } from "../servicios/api";
import { guardar, leerGuardado } from "../servicios/persistencia";
import PasoArchivosUnir from "./PasoArchivosUnir";
import PasoColumnasUnir from "./PasoColumnasUnir";
import PasoResultadoUnir from "./PasoResultadoUnir";

interface Props {
  /** Avisa a la cabecera de si hay una descarga generada en marcha en el paso (en
   *  cola o generándose): mientras tanto, «Terminar y borrar» queda desactivado. */
  onDescargaEnMarcha?: (enMarcha: boolean) => void;
  asegurarSesion: () => Promise<string>;
  /** «Atrás» desde el primer paso: vuelve al inicio sin borrar nada. */
  onInicio: () => void;
}

const DESCRIPCIONES: Record<Paso, string> = {
  1: "Suba las partes que quiere juntar, en el orden en que deben ir.",
  2: "Revise qué columnas tendrá el archivo unido y en qué archivos falta alguna.",
  3: "Revise el resultado y descárguelo con el formato del primero o sólo con los datos.",
};

export default function AsistenteUnir({
  asegurarSesion,
  onInicio,
  onDescargaEnMarcha,
}: Props) {
  const [estado, despachar] = useReducer(
    reductor,
    estadoInicial,
    (inicial) => leerGuardado<EstadoUnir>("unir") ?? inicial,
  );
  const [ranura, setRanura] = useState<HTMLDivElement | null>(null);
  const direccion = useDireccionPaso(estado.paso);

  useEffect(() => guardar("unir", { ...estado, error: null }), [estado]);

  /** La sesión la gestiona la aplicación; aquí sólo se guarda para los pasos. */
  const asegurarYGuardar = useCallback(async () => {
    const identificador = await asegurarSesion();
    if (!estado.sesion) despachar({ tipo: "sesion", valor: identificador });
    return identificador;
  }, [asegurarSesion, estado.sesion]);

  // El plan de columnas se pide al llegar al paso 2 si no está (cualquier
  // cambio de archivos lo borra).
  const faltaPlan = estado.paso === 2 && !estado.plan && estado.archivos.length >= 2;
  useEffect(() => {
    if (!faltaPlan || !estado.sesion) return;
    let vigente = true;
    apiUnion
      .plan(estado.sesion)
      .then((plan) => {
        if (vigente) despachar({ tipo: "plan", valor: plan });
      })
      .catch((error) => {
        if (vigente) {
          despachar({
            tipo: "error",
            valor:
              error instanceof ErrorApi ? error.message : "No se pudo preparar el plan.",
          });
        }
      });
    return () => {
      vigente = false;
    };
  }, [faltaPlan, estado.sesion]);

  // Mientras la unión corre, salir del paso la dejaría corriendo en el
  // servidor sin nadie que la espere: se cancela desde el propio paso.
  // La copia con formato también va en segundo plano: mientras corre, lo mismo.
  const [descargaEnMarcha, setDescargaEnMarcha] = useState(false);
  useAvisarEnMarcha(descargaEnMarcha, onDescargaEnMarcha);
  const enMarcha = tareaEnMarcha(estado) || descargaEnMarcha;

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
            <PasoArchivosUnir
              estado={estado}
              despachar={despachar}
              asegurarSesion={asegurarYGuardar}
            />
          )}
          {estado.paso === 2 && <PasoColumnasUnir estado={estado} despachar={despachar} />}
          {estado.paso === 3 && (
            <PasoResultadoUnir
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
        {estado.paso === 1 && !puedeAvanzar(estado, 1) && (
          <PistaAccion>Cargue al menos dos archivos para continuar</PistaAccion>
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
            Ver el resultado
            <ChevronRight size={17} className="-mr-1" />
          </Boton>
        )}
      </BarraAcciones>
    </>
  );
}
