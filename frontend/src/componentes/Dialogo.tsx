import { type ReactNode, useEffect, useId, useRef } from "react";

import Boton from "./Boton";
import { useClicFuera } from "./useClicFuera";

interface Props {
  abierto: boolean;
  titulo: string;
  children: ReactNode;
  textoConfirmar: string;
  onConfirmar: () => void;
  onCancelar: () => void;
  /** Rojo y con «Cancelar» enfocado: para lo que no tiene vuelta atrás. */
  destructivo?: boolean;
  cargando?: boolean;
  icono?: ReactNode;
  /** Una salida mejor que confirmar, p. ej. «Descargar y terminar». Con ella,
   *  los botones se apilan como en las alertas de tres opciones de Apple. */
  alternativa?: {
    texto: string;
    onClick: () => void;
    cargando?: boolean;
    /** Mientras trabaja, todavía se puede cancelar sin que pase nada (p. ej.
     *  mientras el servidor prepara el archivo): «Cancelar», Esc y el clic
     *  fuera siguen activos y quien la usa deja de esperar en `onCancelar`. */
    cancelable?: boolean;
    /** Qué está haciendo mientras trabaja («Preparando el archivo…»). */
    estado?: string;
  };
}

/** Alerta al estilo de Apple sobre `<dialog>` nativo: el navegador ya se
 *  encarga de atrapar el foco, de cerrar con Esc y de dejar inerte lo de
 *  detrás, que es justo lo que hay que proteger en un momento así.
 *
 *  Se reserva para lo que de verdad lo merece (borrar datos, escribir en el
 *  base): si se usara para todo, la gente aprendería a aceptarla sin leer. */
export default function Dialogo({
  abierto,
  titulo,
  children,
  textoConfirmar,
  onConfirmar,
  onCancelar,
  destructivo = false,
  cargando = false,
  icono,
  alternativa,
}: Props) {
  const dialogo = useRef<HTMLDialogElement>(null);
  const idTitulo = useId();
  const idMensaje = useId();

  useEffect(() => {
    const elemento = dialogo.current;
    if (!elemento) return;
    if (abierto && !elemento.open) {
      elemento.showModal();
      // showModal enfoca el primer botón; aquí se elige cuál: Cancelar si la
      // acción no tiene vuelta atrás, la confirmación si la tiene.
      elemento.querySelector<HTMLElement>("[data-enfoque]")?.focus();
    }
    if (!abierto && elemento.open) elemento.close();
  }, [abierto]);

  // Mientras la alternativa trabaja tampoco se cierra: al terminar borraría la
  // sesión con el diálogo ya cerrado, como si se hubiera cancelado. Salvo si
  // todavía es cancelable (esperando a que se prepare el archivo): entonces
  // cancelar deja de esperar y no borra nada.
  const alternativaOcupada = Boolean(alternativa?.cargando && !alternativa.cancelable);
  const ocupado = cargando || alternativaOcupada;
  // Un clic fuera de la tarjeta (en el velo) equivale a cancelar.
  const clicFuera = useClicFuera(() => {
    if (!ocupado) onCancelar();
  });

  return (
    <dialog
      ref={dialogo}
      aria-labelledby={idTitulo}
      aria-describedby={idMensaje}
      onCancel={(evento) => {
        // Esc: se cierra desde el estado, no desde el navegador, para que los
        // dos no se desincronicen.
        evento.preventDefault();
        if (!ocupado) onCancelar();
      }}
      {...clicFuera}
      className="dialogo m-auto w-[min(22rem,calc(100vw-2rem))] rounded-2xl bg-elevada p-0 text-tinta shadow-[0_0_0_0.5px_rgb(0_0_0/0.1),0_24px_60px_rgb(0_0_0/0.28)]"
    >
      {abierto && (
        <div className="px-5 pt-5 pb-4 text-center">
          {icono && (
            <div className="mx-auto mb-3 flex size-11 items-center justify-center rounded-full bg-relleno">
              {icono}
            </div>
          )}
          <h2 id={idTitulo} className="text-[1.0625rem] leading-snug font-semibold text-balance">
            {titulo}
          </h2>
          <div
            id={idMensaje}
            className="mt-1.5 text-[0.8125rem] leading-relaxed text-pretty text-tenue"
          >
            {children}
          </div>
          {alternativa && (
            // Siempre en el DOM, para que el lector de pantalla anuncie el cambio.
            <p role="status" className="mt-3 text-[0.8125rem] leading-relaxed text-tenue empty:hidden">
              {alternativa.cargando ? alternativa.estado : null}
            </p>
          )}
          {alternativa ? (
            <div className="mt-5 flex flex-col gap-2">
              <Boton
                onClick={alternativa.onClick}
                cargando={alternativa.cargando}
                disabled={cargando}
                className="w-full justify-center"
              >
                {alternativa.texto}
              </Boton>
              <Boton
                tono="peligro"
                onClick={onConfirmar}
                cargando={cargando}
                disabled={alternativa.cargando}
                className="w-full justify-center"
              >
                {textoConfirmar}
              </Boton>
              <Boton
                tono="sutil"
                onClick={onCancelar}
                disabled={ocupado}
                data-enfoque=""
                className="w-full justify-center"
              >
                Cancelar
              </Boton>
            </div>
          ) : (
          <div className="mt-5 grid grid-cols-2 gap-2.5">
            <Boton
              tono="secundario"
              onClick={onCancelar}
              disabled={cargando}
              data-enfoque={destructivo ? "" : undefined}
              className="w-full justify-center"
            >
              Cancelar
            </Boton>
            <Boton
              tono={destructivo ? "peligro-lleno" : "primario"}
              onClick={onConfirmar}
              cargando={cargando}
              data-enfoque={destructivo ? undefined : ""}
              className="w-full justify-center"
            >
              {textoConfirmar}
            </Boton>
          </div>
          )}
        </div>
      )}
    </dialog>
  );
}
