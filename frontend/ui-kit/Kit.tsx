import { type ReactNode, useState } from "react";

import { CLASE_CAMPO_COMPACTO } from "../src/componentes/Campo";
import IconoTarea, { ASPECTO, type TareaConAspecto } from "../src/componentes/IconoTarea";
import SelectorTema from "../src/componentes/SelectorTema";
import { Color, Forma, Movimiento, Tipografia } from "./Fundamentos";
import { Avisos, Botones, Datos, Estructura, Formularios } from "./Piezas";

const SECCIONES: [string, string, () => ReactNode][] = [
  ["color", "Color", Color],
  ["texto", "Texto", Tipografia],
  ["forma", "Forma", Forma],
  ["movimiento", "Movimiento", Movimiento],
  ["botones", "Botones", Botones],
  ["formularios", "Formularios", Formularios],
  ["avisos", "Avisos y estados", Avisos],
  ["datos", "Datos", Datos],
  ["estructura", "Estructura", Estructura],
];

export default function Kit() {
  const [tarea, setTarea] = useState<TareaConAspecto>("cruce");
  return (
    <div data-tarea={tarea} className="min-h-dvh bg-fondo text-tinta">
      <header className="material sticky top-0 z-30 border-b border-borde">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5 sm:px-6">
          <IconoTarea tarea={tarea} />
          <h1 className="mr-auto text-titular font-semibold">Ui-kit</h1>
          <label className="flex items-center gap-2 text-nota text-tenue">
            Tarea
            <select
              value={tarea}
              onChange={(evento) => setTarea(evento.target.value as TareaConAspecto)}
              className={CLASE_CAMPO_COMPACTO}
            >
              {Object.keys(ASPECTO).map((nombre) => (
                <option key={nombre}>{nombre}</option>
              ))}
            </select>
          </label>
          <SelectorTema />
        </div>
      </header>
      <div className="mx-auto max-w-6xl gap-10 px-4 py-8 sm:px-6 lg:grid lg:grid-cols-[11rem_1fr]">
        <nav aria-label="Secciones" className="max-lg:hidden">
          <ul className="sticky top-24 flex flex-col">
            {SECCIONES.map(([id, titulo]) => (
              <li key={id}>
                <a
                  href={`#${id}`}
                  className="block rounded-control px-3 py-1.5 text-sm text-tenue hover:bg-relleno hover:text-tinta"
                >
                  {titulo}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <main className="flex min-w-0 flex-col gap-14">
          {SECCIONES.map(([id, titulo, Seccion]) => (
            <section key={id} id={id} className="scroll-mt-24">
              <h2 className="titulo-grande mb-5">{titulo}</h2>
              <div className="flex flex-col gap-5">
                <Seccion />
              </div>
            </section>
          ))}
        </main>
      </div>
    </div>
  );
}
