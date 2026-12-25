import { type KeyboardEvent, type ReactNode, useLayoutEffect, useRef, useState } from "react";

import { numero } from "../servicios/formato";
import { CLASE_CAMPO_COMPACTO, CLASE_ETIQUETA } from "./Campo";

interface Opcion<T extends string> {
  valor: T;
  etiqueta: string;
  /** Si se da, el botón muestra sólo el icono y la etiqueta queda como nombre
   *  accesible y como ayuda al pasar el puntero. */
  icono?: ReactNode;
  /** Cifra pequeña junto a la etiqueta, p. ej. cuántos cambios hay de ese tipo. */
  cuenta?: number;
  /** Se ve, pero no se puede elegir (quien la usa explica por qué). */
  desactivada?: boolean;
}

interface Props<T extends string> {
  opciones: Opcion<T>[];
  valor: T;
  onCambio: (valor: T) => void;
  etiqueta: string;
  /** Texto visible encima en el celular, donde es un desplegable y sin él no se
   *  sabe qué se elige. */
  rotulo?: string;
  /** Todo el control queda quieto (p. ej. mientras se prepara una descarga que
   *  depende de lo elegido). */
  desactivado?: boolean;
}

/** Control segmentado de Apple: un canal gris con una pastilla blanca que se
 *  desliza hasta la opción elegida. La pastilla es un solo elemento que se
 *  mueve (no un fondo que aparece y desaparece en cada botón), así se ve de
 *  dónde viene y a dónde va.
 *
 *  Con teclado es un único punto de parada (como un grupo de radio): Tab entra
 *  en la opción elegida y las flechas cambian de opción. */
export default function ControlSegmentado<T extends string>({
  opciones,
  valor,
  onCambio,
  etiqueta,
  rotulo,
  desactivado = false,
}: Props<T>) {
  const contenedor = useRef<HTMLDivElement>(null);
  // Con las flechas la pastilla cambia sin deslizarse: se recorre deprisa.
  const [porTeclado, setPorTeclado] = useState(false);
  const [pastilla, setPastilla] = useState<{ izquierda: number; ancho: number } | null>(null);

  useLayoutEffect(() => {
    const medir = () => {
      const boton = contenedor.current?.querySelector<HTMLButtonElement>(
        `[data-valor="${CSS.escape(valor)}"]`,
      );
      if (boton) setPastilla({ izquierda: boton.offsetLeft, ancho: boton.offsetWidth });
    };
    medir();
    // Si cambia el ancho (otra tipografía, la ventana, una cifra que crece),
    // la pastilla se recoloca en vez de quedarse a medio botón.
    if (!contenedor.current || typeof ResizeObserver === "undefined") return;
    const observador = new ResizeObserver(medir);
    observador.observe(contenedor.current);
    return () => observador.disconnect();
  }, [valor, opciones]);

  function moverCon(evento: KeyboardEvent<HTMLDivElement>) {
    const pasos: Record<string, number> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
    let destino: number | null = null;
    const actual = opciones.findIndex((opcion) => opcion.valor === valor);
    // Las desactivadas se saltan, como en un grupo de radio.
    const siguiente = (desde: number, paso: number) => {
      for (let intento = 1; intento <= opciones.length; intento += 1) {
        const indice = (desde + paso * intento + opciones.length * intento) % opciones.length;
        if (!opciones[indice].desactivada) return indice;
      }
      return null;
    };
    if (evento.key in pasos) {
      destino = siguiente(actual, pasos[evento.key]);
    } else if (evento.key === "Home") {
      destino = siguiente(-1, 1);
    } else if (evento.key === "End") {
      destino = siguiente(opciones.length, -1);
    }
    if (destino === null) return;
    evento.preventDefault();
    setPorTeclado(true);
    onCambio(opciones[destino].valor);
    contenedor.current
      ?.querySelector<HTMLButtonElement>(`[data-valor="${CSS.escape(opciones[destino].valor)}"]`)
      ?.focus();
  }

  // Con texto y en pantallas estrechas, las opciones no caben en una fila: se
  // cambia a un desplegable (lo que haría iOS con un menú). Los de sólo icono,
  // como el del tema, caben siempre.
  const soloIconos = opciones.every((opcion) => opcion.icono);
  const lista = soloIconos ? null : (
    <select
      aria-label={etiqueta}
      value={valor}
      onChange={(evento) => onCambio(evento.target.value as T)}
      disabled={desactivado}
      className={`${CLASE_CAMPO_COMPACTO} max-w-full font-medium sm:hidden`}
    >
      {opciones.map((opcion) => (
        <option key={opcion.valor} value={opcion.valor} disabled={opcion.desactivada}>
          {opcion.etiqueta}
          {opcion.cuenta !== undefined ? ` (${numero(opcion.cuenta)})` : ""}
        </option>
      ))}
    </select>
  );
  const desplegable = rotulo ? (
    <span className="flex max-w-full flex-col gap-1.5 sm:hidden">
      <span aria-hidden className={CLASE_ETIQUETA}>
        {rotulo}
      </span>
      {lista}
    </span>
  ) : (
    lista
  );

  return (
    <>
    {desplegable}
    <div
      ref={contenedor}
      role="radiogroup"
      aria-label={etiqueta}
      onKeyDown={moverCon}
      className={`relative auto-cols-fr grid-flow-col rounded-[0.5625rem] bg-relleno p-0.5 ${
        soloIconos ? "inline-grid" : "hidden sm:inline-grid"
      }`}
    >
      {pastilla && (
        <span
          aria-hidden
          className={`absolute top-0.5 bottom-0.5 left-0 rounded-[0.4375rem] bg-pastilla shadow-pastilla ${
            porTeclado ? "" : "transition-transform duration-300 ease-resorte motion-reduce:transition-none"
          }`}
          style={{ width: pastilla.ancho, transform: `translateX(${pastilla.izquierda}px)` }}
        />
      )}
      {opciones.map((opcion) => {
        const elegida = opcion.valor === valor;
        return (
          <button
            key={opcion.valor}
            type="button"
            role="radio"
            aria-checked={elegida}
            tabIndex={elegida ? 0 : -1}
            data-valor={opcion.valor}
            onClick={() => {
              setPorTeclado(false);
              onCambio(opcion.valor);
            }}
            disabled={opcion.desactivada || desactivado}
            aria-label={opcion.icono ? opcion.etiqueta : undefined}
            title={opcion.icono ? opcion.etiqueta : undefined}
            className={`relative z-10 flex items-center justify-center gap-1.5 rounded-[0.4375rem] py-1 text-nota whitespace-nowrap transition-colors ${
              opcion.icono ? "min-h-10 min-w-10 px-2 sm:min-h-6 sm:min-w-8" : "px-3"
            } ${elegida ? "font-semibold text-tinta" : "font-medium text-tenue hover:text-tinta"} disabled:cursor-not-allowed disabled:opacity-45 disabled:hover:text-tenue`}
          >
            {opcion.icono ?? opcion.etiqueta}
            {opcion.cuenta !== undefined && (
              <span className={`cifra text-mini font-medium ${elegida ? "text-tinta" : "text-tenue"}`}>
                {numero(opcion.cuenta)}
              </span>
            )}
          </button>
        );
      })}
    </div>
    </>
  );
}
