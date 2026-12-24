import { type MouseEvent, useRef } from "react";

/** Para cerrar un `<dialog>` con un clic en el velo; se ponen en el propio diálogo.
 *
 *  Tiene que haberse pulsado también fuera: al seleccionar texto y soltar el ratón en el
 *  velo, el navegador da el clic por hecho en el diálogo entero y se cerraría. */
export function useClicFuera(cerrar: () => void) {
  const pulsadoFuera = useRef(false);
  return {
    onMouseDown: (evento: MouseEvent<HTMLDialogElement>) => {
      pulsadoFuera.current = evento.target === evento.currentTarget;
    },
    onClick: (evento: MouseEvent<HTMLDialogElement>) => {
      if (pulsadoFuera.current && evento.target === evento.currentTarget) cerrar();
    },
  };
}
