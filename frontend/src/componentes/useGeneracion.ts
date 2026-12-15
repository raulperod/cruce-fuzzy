import { useEffect, useRef, useState } from "react";

import { ErrorApi, api } from "../servicios/api";
import type { Progreso, RespuestaLanzamientoTarea, RespuestaSalida } from "../tipos/api";
import {
  CODIGOS_DEFINITIVOS,
  INTERVALO_SONDEO_MS,
  PRIMERA_REPREGUNTA_MS,
  useSondeo,
  type AvisoSondeo,
} from "./useSondeo";

/** Fallas seguidas con las que `esperarGeneracion` deja de esperar: las mismas
 *  con los que el sondeo avisa. */
const FALLOS_PARA_RENDIRSE = 3;

export interface OpcionesGeneracion<M extends string> {
  /** El progreso de una generación (`id_generacion`) de la sesión. */
  consultar: (sesion: string, generacion: string) => Promise<Progreso>;
  /** Su resultado, con el `id_descarga` que se baja. */
  recoger: (sesion: string, generacion: string) => Promise<RespuestaSalida>;
  /** El archivo ya se entregó al navegador; `motivo` dice cuál de los botones
   *  del paso lo pidió. */
  alDescargar?: (motivo: M) => void;
  /** No se pudo: al lanzar, la generación terminó con un error del servidor
   *  (su mensaje, el del error de dominio), o se dejó de esperar. */
  alFallar: (mensaje: string) => void;
  /** El mensaje cuando el error no trae uno propio. */
  mensajeFallo: string;
  /** El aviso de las fallas seguidas del sondeo cuando no traen mensaje. */
  sinContacto: string;
}

export interface Generacion<M extends string> {
  /** Lanzando o siguiendo una generación: el paso no deja salir ni lanzar otra. */
  enMarcha: boolean;
  /** Qué se está generando (para el botón que lleva el indicador). */
  motivo: M | null;
  /** El último progreso recibido; nulo hasta la primera respuesta. */
  progreso: Progreso | null;
  aviso: AvisoSondeo | null;
  dejarDeEsperar: () => void;
  /** Lanza la generación (`lanzar`) y la sigue hasta descargar el archivo. */
  generar: (
    motivo: M,
    sesion: string | (() => Promise<string>),
    lanzar: (sesion: string) => Promise<RespuestaLanzamientoTarea>,
  ) => Promise<void>;
}

interface EnCurso<M> {
  sesion: string;
  id: string;
  motivo: M;
}

/** Una descarga que el servidor genera en segundo plano, desde un paso.
 *
 *  Sigue el mismo flujo que la copia marcada de Comparar: se lanza, se sigue
 *  su progreso con `useSondeo` y, al completar, se pide el resultado y se baja
 *  con `api.descargar`. No hay forma de cancelar una generación en el servidor:
 *  sólo se ofrece «Dejar de esperar», junto al aviso de que no responde. */
export function useGeneracion<M extends string>(opciones: OpcionesGeneracion<M>): Generacion<M> {
  const [enCurso, setEnCurso] = useState<EnCurso<M> | null>(null);
  const [lanzando, setLanzando] = useState<M | null>(null);
  const [progreso, setProgreso] = useState<Progreso | null>(null);
  // La guarda contra un doble lanzamiento: el estado de React no cambia hasta el
  // siguiente render, así que dos clics en el mismo ciclo lanzarían dos
  // generaciones. Se ocupa al lanzar y se libera al soltar la generación o si
  // no se llegó a lanzar.
  const ocupada = useRef(false);
  const ultimas = useRef(opciones);
  useEffect(() => {
    ultimas.current = opciones;
  });
  const montado = useRef(true);
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  const soltar = () => {
    ocupada.current = false;
    setEnCurso(null);
    setProgreso(null);
  };
  const sondeo = useSondeo({
    sesion: enCurso?.sesion ?? null,
    idTarea: enCurso?.id ?? null,
    activo: enCurso !== null,
    consultar: (sesion, generacion) => ultimas.current.consultar(sesion, generacion),
    recoger: (sesion, generacion) => ultimas.current.recoger(sesion, generacion),
    alProgresar: setProgreso,
    alCompletar: (salida) => {
      if (!enCurso) return;
      soltar();
      api.descargar(enCurso.sesion, salida);
      ultimas.current.alDescargar?.(enCurso.motivo);
    },
    alFallar: (fallido) => {
      soltar();
      ultimas.current.alFallar(fallido.mensaje_error ?? ultimas.current.mensajeFallo);
    },
    alPerder: (mensaje) => {
      soltar();
      ultimas.current.alFallar(mensaje);
    },
    sinContacto: opciones.sinContacto,
  });

  async function generar(
    motivo: M,
    sesion: string | (() => Promise<string>),
    lanzar: (sesion: string) => Promise<RespuestaLanzamientoTarea>,
  ) {
    if (ocupada.current) return;
    ocupada.current = true;
    setLanzando(motivo);
    try {
      const id = typeof sesion === "string" ? sesion : await sesion();
      const { id_tarea: generacion } = await lanzar(id);
      if (montado.current) setEnCurso({ sesion: id, id: generacion, motivo });
    } catch (error) {
      ocupada.current = false;
      ultimas.current.alFallar(
        error instanceof ErrorApi ? error.message : ultimas.current.mensajeFallo,
      );
    } finally {
      if (montado.current) setLanzando(null);
    }
  }

  return {
    enMarcha: lanzando !== null || enCurso !== null,
    motivo: lanzando ?? enCurso?.motivo ?? null,
    progreso,
    aviso: sondeo.aviso,
    dejarDeEsperar: sondeo.dejarDeEsperar,
    generar,
  };
}

/** Espera, o deja de esperar en cuanto se aborta `senal` (sin lanzar: quien
 *  espera lo comprueba al volver). */
function esperar(milisegundos: number, senal?: AbortSignal): Promise<void> {
  return new Promise((resolver) => {
    const reloj = window.setTimeout(resolver, milisegundos);
    senal?.addEventListener(
      "abort",
      () => {
        window.clearTimeout(reloj);
        resolver();
      },
      { once: true },
    );
  });
}

/** Lo que lanza `esperarGeneracion` cuando se deja de esperar (su `senal`). */
export class EsperaCancelada extends Error {
  constructor() {
    super("Se dejó de esperar el archivo.");
    this.name = "EsperaCancelada";
  }
}

/** Lanza una generación y espera su resultado, sin interfaz: para «Descargar y
 *  terminar» y «Descargar y salir», que bajan el archivo entero
 *  (`api.descargarEntero`) antes de borrar la sesión.
 *
 *  Pregunta por el progreso cada medio segundo. Una falla suelta no cuenta: a la
 *  tercera seguida (del progreso o, aparte, del resultado) se rinde con el
 *  último error, igual que si el servidor dice que la generación o la sesión
 *  ya no existen. Si la generación termina con error, lanza un `ErrorApi` con
 *  su código y su mensaje. Con `senal` abortada deja de esperar y lanza
 *  `EsperaCancelada` (la generación sigue en el servidor hasta caducar).
 *  Quien llama no borra nada si esto falla. */
export async function esperarGeneracion(
  lanzar: () => Promise<RespuestaLanzamientoTarea>,
  consultar: (generacion: string) => Promise<Progreso>,
  recoger: (generacion: string) => Promise<RespuestaSalida>,
  mensajeFallo = "No se pudo generar el archivo.",
  senal?: AbortSignal,
): Promise<RespuestaSalida> {
  const seguir = () => {
    if (senal?.aborted) throw new EsperaCancelada();
  };
  seguir();
  const { id_tarea: generacion } = await lanzar();
  let fallosProgreso = 0;
  let fallosResultado = 0;
  let vueltas = 0;
  const contar = (error: unknown, fallos: number) => {
    const definitivo = error instanceof ErrorApi && CODIGOS_DEFINITIVOS.has(error.codigo);
    if (definitivo || fallos >= FALLOS_PARA_RENDIRSE) throw error;
  };
  for (;;) {
    seguir();
    let progreso: Progreso | null = null;
    try {
      progreso = await consultar(generacion);
      fallosProgreso = 0;
    } catch (error) {
      fallosProgreso += 1;
      contar(error, fallosProgreso);
    }
    if (progreso?.estado === "error") {
      throw new ErrorApi(
        progreso.mensaje_error ?? mensajeFallo,
        progreso.codigo_error ?? "ERROR_DESCONOCIDO",
      );
    }
    if (progreso?.estado === "completado") {
      try {
        return await recoger(generacion);
      } catch (error) {
        fallosResultado += 1;
        contar(error, fallosResultado);
      }
    }
    vueltas += 1;
    await esperar(vueltas === 1 ? PRIMERA_REPREGUNTA_MS : INTERVALO_SONDEO_MS, senal);
  }
}
