import { useEffect, useState } from "react";

import Boton from "../src/componentes/Boton";
import Tarjeta from "../src/componentes/Tarjeta";
import { CABECERA_TABLA, CELDA_TABLA, MARCO_TABLA, TABLA } from "../src/componentes/tabla";

type Rgb = [number, number, number];

const lienzo = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;

/** El color tal como se ve sobre un fondo: así también cuentan los que son translúcidos. */
function pintado(color: string, fondo: string): Rgb {
  lienzo.fillStyle = fondo;
  lienzo.fillRect(0, 0, 1, 1);
  lienzo.fillStyle = color;
  lienzo.fillRect(0, 0, 1, 1);
  const [r, g, b] = lienzo.getImageData(0, 0, 1, 1).data;
  return [r, g, b];
}

function luminancia(color: Rgb): number {
  const [r, g, b] = color.map((canal) => {
    const valor = canal / 255;
    return valor <= 0.04045 ? valor / 12.92 : ((valor + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contraste(a: Rgb, b: Rgb): number {
  const [clara, oscura] = [luminancia(a), luminancia(b)].sort((x, y) => y - x);
  return (clara + 0.05) / (oscura + 0.05);
}

/** Texto, relleno y dónde se usa. El contraste se mide aquí mismo, con el tema puesto. */
const PAREJAS = [
  ["tinta", "superficie", "Texto en una tarjeta"],
  ["tenue", "fondo", "Texto secundario en la página"],
  ["tenue", "superficie", "Texto secundario en una tarjeta"],
  ["acento-oscuro", "relleno", "Botón secundario"],
  ["sobre-acento", "acento-solido", "Botón principal"],
  ["acento-oscuro", "acento-suave", "Opción elegida"],
  ["exito", "exito-suave", "Etiqueta de éxito"],
  ["alerta", "alerta-suave", "Etiqueta de aviso"],
  ["fallo-oscuro", "relleno", "Botón de peligro"],
  ["sobre-acento", "fallo-solido", "Confirmar un borrado"],
] as const;

function Parejas() {
  const [medidas, setMedidas] = useState<number[]>([]);
  const [caja, setCaja] = useState<HTMLTableElement | null>(null);
  useEffect(() => {
    if (!caja) return;
    const medir = () => {
      const estilo = getComputedStyle(caja);
      const valor = (nombre: string) => estilo.getPropertyValue(`--color-${nombre}`).trim();
      setMedidas(
        PAREJAS.map(([texto, relleno]) => {
          const fondo = pintado(valor(relleno), valor("superficie"));
          return contraste(pintado(valor(texto), `rgb(${fondo.join(" ")})`), fondo);
        }),
      );
    };
    medir();
    const vigia = new MutationObserver(medir);
    vigia.observe(document.documentElement, { attributeFilter: ["data-tema"] });
    const tarea = caja.closest("[data-tarea]");
    if (tarea) vigia.observe(tarea, { attributeFilter: ["data-tarea"] });
    return () => vigia.disconnect();
  }, [caja]);

  return (
    <div className={MARCO_TABLA}>
      <table ref={setCaja} className={TABLA}>
        <thead>
          <tr>
            <th className={CABECERA_TABLA}>Así se ve</th>
            <th className={CABECERA_TABLA}>Uso</th>
            <th className={`${CABECERA_TABLA} max-sm:hidden`}>Texto y relleno</th>
            <th className={`${CABECERA_TABLA} text-right`}>Contraste</th>
          </tr>
        </thead>
        <tbody>
          {PAREJAS.map(([texto, relleno, uso], indice) => (
            <tr key={uso}>
              <td className={CELDA_TABLA}>
                <span
                  className="inline-block rounded-control px-2.5 py-1 font-medium"
                  style={{
                    color: `var(--color-${texto})`,
                    background: `var(--color-${relleno})`,
                  }}
                >
                  Texto
                </span>
              </td>
              <td className={CELDA_TABLA}>{uso}</td>
              <td className={`${CELDA_TABLA} font-mono text-tenue max-sm:hidden`}>
                {texto} · {relleno}
              </td>
              <td className={`${CELDA_TABLA} text-right tabular-nums`}>
                {medidas[indice]?.toLocaleString("es-MX", { maximumFractionDigits: 1 })}:1
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Muestras({ nombres }: { nombres: string[] }) {
  return (
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
      {nombres.map((nombre) => (
        <li key={nombre} className="min-w-0">
          <span
            aria-hidden
            className="block h-12 rounded-control inset-ring inset-ring-borde"
            style={{ background: `var(--color-${nombre})` }}
          />
          <span className="mt-1.5 block truncate font-mono text-xs text-tenue">{nombre}</span>
        </li>
      ))}
    </ul>
  );
}

export function Color() {
  return (
    <>
      <Tarjeta titulo="Fondos, texto y bordes" descripcion="Iguales en todas las tareas.">
        <Muestras
          nombres={[
            "fondo", "superficie", "elevada", "relleno", "borde", "borde-fuerte", "tinta", "tenue",
          ]}
        />
      </Tarjeta>
      <Tarjeta
        titulo="Color de la tarea"
        descripcion="Cambia con data-tarea. Elija otra tarea arriba y todo lo de esta página la sigue."
      >
        <Muestras
          nombres={[
            "acento", "acento-oscuro", "acento-solido", "acento-solido-activo", "acento-suave",
            "sobre-acento",
          ]}
        />
      </Tarjeta>
      <Tarjeta titulo="Estado" descripcion="Siempre con un icono o una palabra: nunca sólo el color.">
        <Muestras
          nombres={[
            "exito", "exito-suave", "alerta", "alerta-suave", "fallo", "fallo-oscuro",
            "fallo-suave", "fallo-solido",
          ]}
        />
      </Tarjeta>
      <Tarjeta
        titulo="Contraste"
        descripcion="Medido con el tema y la tarea puestos. El mínimo es 4,5:1."
      >
        <Parejas />
      </Tarjeta>
    </>
  );
}

const TEXTOS = [
  ["titulo-grande", "El título de la pantalla o del paso"],
  ["titular", "El título de una tarjeta"],
  ["text-cuerpo", "La descripción de un paso"],
  ["text-sm", "Lo normal dentro de una tarjeta"],
  ["text-nota", "Tablas y controles compactos"],
  ["pie", "Ayudas y detalles secundarios"],
  ["text-mini", "Sólo dentro de una etiqueta"],
] as const;

export function Tipografia() {
  return (
    <Tarjeta descripcion="La fuente del sistema, sin descargar nada." titulo="Tamaños de texto">
      <dl className="-my-3 divide-y divide-borde">
        {TEXTOS.map(([clase, uso]) => (
          <div
            key={clase}
            className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 py-3"
          >
            <dd className={clase}>{uso}</dd>
            <dt className="font-mono text-xs text-tenue">{clase}</dt>
          </div>
        ))}
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 py-3">
          <dd className="cifra text-cifra font-semibold">12,480</dd>
          <dt className="font-mono text-xs text-tenue">cifra text-cifra</dt>
        </div>
      </dl>
    </Tarjeta>
  );
}

const RADIOS = [
  ["rounded-control", "Botones y campos"],
  ["rounded-panel", "Un recuadro dentro de una tarjeta"],
  ["rounded-tarjeta", "Tarjetas"],
  ["rounded-dialogo", "Diálogos y barra de acciones"],
] as const;
const SOMBRAS = [
  ["shadow-pastilla", "La pastilla de un control"],
  ["shadow-alzada", "Una tarjeta bajo el puntero"],
  ["shadow-barra", "La barra de acciones"],
  ["shadow-menu", "Un menú"],
  ["shadow-dialogo", "Un diálogo"],
] as const;

function Formas({ lista, base }: { lista: readonly (readonly [string, string])[]; base: string }) {
  return (
    <ul className="grid gap-5 sm:grid-cols-3 lg:grid-cols-5">
      {lista.map(([clase, uso]) => (
        <li key={clase}>
          <span aria-hidden className={`block h-16 ${base} ${clase}`} />
          <span className="mt-2.5 block font-mono text-xs">{clase}</span>
          <span className="pie block">{uso}</span>
        </li>
      ))}
    </ul>
  );
}

export function Forma() {
  return (
    <>
      <Tarjeta titulo="Esquinas">
        <Formas lista={RADIOS} base="bg-acento-suave inset-ring inset-ring-acento/40" />
      </Tarjeta>
      <Tarjeta
        titulo="Sombras"
        descripcion="Sólo lo que flota lleva sombra. Una tarjeta quieta se distingue por su fondo."
      >
        <Formas lista={SOMBRAS} base="rounded-panel bg-elevada" />
      </Tarjeta>
    </>
  );
}

const MOVIMIENTOS = [
  ["desplegar", "Algo que aparece porque usted lo pidió"],
  ["paso", "Un paso nuevo del asistente"],
  ["tarde", "Un «Cargando…»: espera 300 ms antes de verse"],
] as const;

export function Movimiento() {
  const [vez, setVez] = useState(0);
  return (
    <Tarjeta
      titulo="Entradas"
      descripcion="Una curva para casi todo (ease-salida) y otra para lo que se desliza (ease-resorte). Nada dura más de 300 ms."
      accion={
        <Boton tono="secundario" tamano="compacto" onClick={() => setVez((antes) => antes + 1)}>
          Repetir
        </Boton>
      }
    >
      <ul key={vez} className="grid gap-3 sm:grid-cols-3">
        {MOVIMIENTOS.map(([clase, uso]) => (
          <li
            key={clase}
            data-direccion={clase === "paso" ? "adelante" : undefined}
            className={`rounded-panel bg-acento-suave px-4 py-5 ${clase}`}
          >
            <span className="block font-mono text-xs text-acento-oscuro">{clase}</span>
            <span className="mt-1 block text-sm">{uso}</span>
          </li>
        ))}
      </ul>
    </Tarjeta>
  );
}
