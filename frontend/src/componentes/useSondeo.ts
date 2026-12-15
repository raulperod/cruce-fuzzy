import { useCallback, useEffect, useRef, useState } from "react";

import { ErrorApi } from "../servicios/api";
import type { Progreso } from "../tipos/api";

/** Cuánto se espera entre una respuesta del sondeo y la siguiente pregunta. */
export const INTERVALO_SONDEO_MS = 500;
/** La primera vez, menos: la primera respuesta casi siempre es «en cola» o recién
 *  empezada, y lo rápido (un .csv, comparar, limpiar) acaba en unas décimas; con medio
 *  segundo de espera se veía tarde. Sólo la primera: después, cada medio segundo. */
export const PRIMERA_REPREGUNTA_MS = 200;

/** Fallas seguidas a partir de las cuales se avisa: una suelta (la red, el
 *  servidor ocupado) no es motivo para dar la tarea por perdida. */
const FALLOS_PARA_AVISAR = 3;

/** Respuestas que dicen que ya no hay nada que esperar: no existe la tarea, ni
 *  la sesión, o el resultado ya no corresponde a los archivos. También la
 *  entrada caducada (401 `NO_AUTENTICADO`): seguir preguntando sólo daría más
 *  401, y no es que el servidor no responda. De llevar a «Entrar» se encarga
 *  el cliente de la API (`escucharEntrada`), no el sondeo. Y el acceso por
 *  internet caducado (Access de Cloudflare redirige a su página): cada pregunta
 *  daría lo mismo hasta recargar, pero la tarea no se suelta (véase `recargar`). */
export const CODIGOS_DEFINITIVOS: ReadonlySet<string> = new Set([
  "SESION_NO_ENCONTRADA",
  "RECURSO_NO_ENCONTRADO",
  "RESULTADO_CADUCADO",
  "NO_AUTENTICADO",
  "ACCESO_INTERNET_CADUCADO",
]);

/** Lo que se dice al soltar una tarea porque la entrada caducó. El mensaje
 *  del servidor («Vuelva a entrar») no serviría: cuando se lea, ya habrá
 *  vuelto a entrar. */
export const MENSAJE_ENTRADA_CADUCADA =
  "Su entrada caducó mientras se seguía la tarea y se dejó de esperarla. " +
  "Vuelva a lanzarla para ver el resultado.";

/** Lo que se dice cuando alguien deja de esperar a una tarea que no responde. */
export const MENSAJE_DEJO_DE_ESPERAR =
  "Dejó de esperar a la tarea. Puede que siga ejecutándose en el servidor: cuando " +
  "vuelva a responder, lo mejor es lanzarla de nuevo.";

export interface OpcionesSondeo<R> {
  sesion: string | null;
  idTarea: string | null;
  /** Si hay que seguir la tarea: lanzada y todavía sin terminar. */
  activo: boolean;
  consultar: (sesion: string, idTarea: string) => Promise<Progreso>;
  /** Pide el resultado cuando la tarea termina bien. */
  recoger: (sesion: string, idTarea: string) => Promise<R>;
  alProgresar?: (progreso: Progreso) => void;
  alCompletar: (resultado: R) => void;
  /** Sin él, una tarea cancelada se trata como una que terminó con error. */
  alCancelar?: () => void;
  /** La tarea terminó con un error en el servidor. */
  alFallar: (progreso: Progreso) => void;
  /** Ya no hay nada que esperar: la tarea o la sesión no existen, o se dejó
   *  de esperar. Hay que soltar la tarea para poder lanzar otra. */
  alPerder: (mensaje: string) => void;
  /** El aviso de las fallas seguidas cuando el error no trae mensaje propio. */
  sinContacto: string;
}

/** El aviso de una tarea que no se puede seguir. */
export interface AvisoSondeo {
  mensaje: string;
  /** Falla de red (no se llegó al servidor) y no un error que el servidor
   *  devolvió: decide si el aviso dice «El servidor no responde». */
  sinConexion: boolean;
  /** El acceso por internet caducó: se dejó de preguntar y hay que recargar la
   *  página. La tarea no se suelta; al recargar se vuelve a seguir. */
  recargar?: boolean;
}

export interface Sondeo {
  /** El aviso tras tres fallas seguidas; nulo mientras responda. */
  aviso: AvisoSondeo | null;
  /** Deja de preguntar en este navegador y suelta la tarea (`alPerder`). */
  dejarDeEsperar: () => void;
}

/** Sigue una tarea en segundo plano preguntando por su progreso.
 *
 *  Pregunta en cuanto se activa y, después, medio segundo tras cada respuesta:
 *  nunca hay dos preguntas en vuelo. Deja de preguntar cuando la tarea ya no
 *  va a cambiar (terminó, falló, se canceló, o el servidor dice que ella o la
 *  sesión ya no existen). Con la conexión caída o una falla pasajera sigue
 *  preguntando: a la tercera falla seguida avisa, y el aviso se quita solo si
 *  vuelve a responder. Si no vuelve, `dejarDeEsperar` es la salida.
 *
 *  Las fallas se cuentan aparte para el progreso y para recoger el resultado:
 *  cualquier respuesta del progreso reinicia su cuenta, así que un resultado
 *  que no se deja recoger no se confunde con un servidor caído, pero tampoco
 *  se reintenta en silencio para siempre.
 *
 *  Las funciones se leen siempre en su última versión (por referencia), así
 *  que no hay cierres sobre estado viejo ni el sondeo se reinicia porque el
 *  padre pinte con funciones nuevas. Al desmontar o al cambiar de tarea no
 *  queda ningún temporizador vivo ni se llama a nada más. */
export function useSondeo<R>(opciones: OpcionesSondeo<R>): Sondeo {
  const { sesion, idTarea, activo } = opciones;
  const ultimas = useRef(opciones);
  useEffect(() => {
    ultimas.current = opciones;
  });

  const clave = activo && sesion && idTarea ? `${sesion}/${idTarea}` : null;
  const [aviso, setAviso] = useState<(AvisoSondeo & { clave: string }) | null>(null);
  const detener = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (!activo || !sesion || !idTarea) return;
    const actual = `${sesion}/${idTarea}`;
    let vigente = true;
    let espera: number | undefined;
    let fallosProgreso = 0;
    let respuestas = 0;
    let fallosResultado = 0;
    const parar = () => {
      vigente = false;
      window.clearTimeout(espera);
    };
    detener.current = parar;

    /** Una falla que no es definitiva: se cuenta, y a la tercera seguida se avisa. */
    function contar(error: unknown, fallos: number) {
      if (fallos < FALLOS_PARA_AVISAR) return;
      setAviso({
        clave: actual,
        mensaje: error instanceof ErrorApi ? error.message : ultimas.current.sinContacto,
        sinConexion: error instanceof ErrorApi && error.codigo === "SIN_CONEXION",
      });
    }

    function definitivo(error: unknown): boolean {
      if (!(error instanceof ErrorApi && CODIGOS_DEFINITIVOS.has(error.codigo))) return false;
      parar();
      if (error.codigo === "ACCESO_INTERNET_CADUCADO") {
        // No es que el servidor no responda, ni hay que soltar la tarea: tras
        // recargar (y pasar otra vez por Access) se sigue donde estaba.
        setAviso({ clave: actual, mensaje: error.message, sinConexion: false, recargar: true });
        return true;
      }
      setAviso(null);
      ultimas.current.alPerder(
        error.codigo === "NO_AUTENTICADO" ? MENSAJE_ENTRADA_CADUCADA : error.message,
      );
      return true;
    }

    async function preguntar() {
      let progreso: Progreso;
      try {
        progreso = await ultimas.current.consultar(sesion!, idTarea!);
      } catch (error) {
        if (!vigente || definitivo(error)) return;
        fallosProgreso += 1;
        contar(error, fallosProgreso);
        if (vigente) espera = window.setTimeout(preguntar, INTERVALO_SONDEO_MS);
        return;
      }
      if (!vigente) return;
      fallosProgreso = 0;
      respuestas += 1;
      ultimas.current.alProgresar?.(progreso);

      if (progreso.estado === "completado") {
        try {
          const resultado = await ultimas.current.recoger(sesion!, idTarea!);
          if (!vigente) return;
          parar();
          setAviso(null);
          ultimas.current.alCompletar(resultado);
        } catch (error) {
          if (!vigente || definitivo(error)) return;
          fallosResultado += 1;
          contar(error, fallosResultado);
          if (vigente) espera = window.setTimeout(preguntar, INTERVALO_SONDEO_MS);
        }
        return;
      }
      if (progreso.estado === "error") {
        parar();
        setAviso(null);
        const { alCancelar, alFallar } = ultimas.current;
        if (progreso.codigo_error === "TAREA_CANCELADA" && alCancelar) alCancelar();
        else alFallar(progreso);
        return;
      }
      setAviso(null);
      espera = window.setTimeout(
        preguntar,
        respuestas === 1 ? PRIMERA_REPREGUNTA_MS : INTERVALO_SONDEO_MS,
      );
    }

    void preguntar();
    return () => {
      parar();
      if (detener.current === parar) detener.current = null;
    };
  }, [activo, sesion, idTarea]);

  const dejarDeEsperar = useCallback(() => {
    detener.current?.();
    detener.current = null;
    setAviso(null);
    ultimas.current.alPerder(MENSAJE_DEJO_DE_ESPERAR);
  }, []);

  return {
    aviso:
      aviso !== null && aviso.clave === clave
        ? { mensaje: aviso.mensaje, sinConexion: aviso.sinConexion, recargar: aviso.recargar }
        : null,
    dejarDeEsperar,
  };
}

/** Avisa a quien lo contiene (el asistente) de si hay una tarea local en
 *  marcha, para que bloquee la barra de pasos como con las demás. Al
 *  desmontar la da por suelta, para no dejar la barra bloqueada. */
export function useAvisarEnMarcha(
  enMarcha: boolean,
  avisar: ((enMarcha: boolean) => void) | undefined,
): void {
  const ultima = useRef(avisar);
  useEffect(() => {
    ultima.current = avisar;
  });
  useEffect(() => {
    ultima.current?.(enMarcha);
  }, [enMarcha]);
  useEffect(() => () => ultima.current?.(false), []);
}
