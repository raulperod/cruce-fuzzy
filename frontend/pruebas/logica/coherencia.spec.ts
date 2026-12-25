/** Que las páginas sigan el ui-kit (docs/convenciones/diseno.md): sin valores a mano, con
 *  los botones y campos comunes, y con contraste suficiente en cada tarea y tema. */

import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

const RAIZ = join(import.meta.dirname, "..", "..");
const FUENTES = readdirSync(join(RAIZ, "src"), { recursive: true, encoding: "utf-8" })
  .filter((ruta) => ruta.endsWith(".tsx"))
  .map((ruta) => ({
    nombre: ruta.replaceAll("\\", "/"),
    texto: readFileSync(join(RAIZ, "src", ruta), "utf-8"),
  }));

/** Dónde aparece un patrón, como «archivo: lo encontrado», salvo en los exentos. */
function hallazgos(patron: RegExp, exentos: string[] = []): string[] {
  return FUENTES.filter(({ nombre }) => !exentos.includes(nombre)).flatMap(({ nombre, texto }) =>
    [...texto.matchAll(patron)].map((hallado) => `${nombre}: ${hallado[0]}`),
  );
}

test.describe("coherencia con el ui-kit", () => {
  test("los textos, esquinas y sombras salen de los valores con nombre", () => {
    expect(hallazgos(/text-\[[\d.]+(rem|px)\]|shadow-\[[^\]]+\]|shadow-(sm|md|lg|xl|2xl)\b/g)).toEqual([]);
    // Las esquinas interiores de un control y las del mosaico dependen de su tamaño.
    const propias = ["componentes/ControlSegmentado.tsx", "componentes/IconoTarea.tsx"];
    expect(hallazgos(/rounded-(\[[^\]]+\]|(sm|md|lg|xl|2xl|3xl)\b)/g, propias)).toEqual([]);
  });

  test("los colores salen de los valores con nombre", () => {
    const paleta =
      /\b(bg|text|border|ring|outline)-(white|black|(gray|slate|zinc|neutral|stone|red|orange|amber|yellow|green|blue|indigo|purple|pink)-\d+)\b|\[#[\da-f]+\]/gi;
    expect(hallazgos(paleta)).toEqual([]);
  });

  test("nada dura más de 300 ms ni usa las curvas de serie", () => {
    // La barra de avance no responde a nadie: acompaña a un trabajo.
    const exentos = ["componentes/BarraProgreso.tsx"];
    const largas = hallazgos(/duration-\[?(\d+)/g, exentos).filter(
      (hallado) => Number(hallado.match(/(\d+)$/)![1]) > 300,
    );
    expect(largas).toEqual([]);
    expect(hallazgos(/transition-all|\bease-(in|out|in-out|linear)\b/g, exentos)).toEqual([]);
  });

  test("un botón es Boton o BotonIcono", () => {
    // Los que no son un botón corriente: opciones de menú, pasos, cabeceras que se abren.
    const propios = [
      "App.tsx",
      "acceso/MenuUsuario.tsx",
      "comparar/PasoDiferencias.tsx",
      "componentes/Boton.tsx",
      "componentes/BotonIcono.tsx",
      "componentes/ControlSegmentado.tsx",
      "componentes/IndicadorPasos.tsx",
      "componentes/Plegable.tsx",
      "componentes/SepararPorColumnas.tsx",
    ];
    expect(hallazgos(/<button\b(?!>)/g, propios)).toEqual([]);
  });

  test("todo desplegable y toda caja de varias líneas llevan la clase de campo", () => {
    // Hasta la línea en que se cierra: dentro hay flechas (=>).
    const etiquetas = /<(select|textarea)\b[\s\S]*?\n\s*\/?>\n/g;
    expect(hallazgos(etiquetas).filter((hallado) => !hallado.includes("CLASE_CAMPO"))).toEqual([]);
  });

  test("las piezas comunes están en la página del kit", () => {
    const kit = ["Kit.tsx", "Fundamentos.tsx", "Piezas.tsx"]
      .map((nombre) => readFileSync(join(RAIZ, "ui-kit", nombre), "utf-8"))
      .join("\n");
    const documento = readFileSync(join(RAIZ, "..", "docs", "convenciones", "diseno.md"), "utf-8");
    const piezas = [
      "Alerta", "AvisoError", "BarraProgreso", "Boton", "BotonIcono", "Campo", "Cifra",
      "ControlSegmentado", "Dialogo", "EncabezadoPantalla", "Etiqueta", "IconoTarea",
      "IndicadorPasos", "Interruptor", "Pantalla", "Plegable", "Tarjeta", "TarjetaOpcion",
      "ZonaCarga", "estados", "tabla",
    ];
    for (const pieza of piezas) {
      expect(kit, pieza).toContain(`src/componentes/${pieza}"`);
      expect(documento, pieza).toContain(`\`${pieza}`);
    }
  });
});

// --- Contraste -------------------------------------------------------------

const CSS = readFileSync(join(RAIZ, "src", "index.css"), "utf-8");
type Valores = Record<string, string>;

/** Los `--color-*` del bloque que empieza con ese selector. */
function bloque(selector: string): Valores {
  const inicio = CSS.indexOf(`\n${selector} {`);
  if (inicio < 0) return {};
  const cuerpo = CSS.slice(inicio, CSS.indexOf("\n}", inicio));
  return Object.fromEntries(
    [...cuerpo.matchAll(/--color-([\w-]+):\s*([^;]+);/g)].map(([, nombre, valor]) => [nombre, valor]),
  );
}

type Rgba = [number, number, number, number];

function leer(color: string): Rgba {
  const hex = color.match(/^#([\da-f]{6})$/i);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return [n >> 16, (n >> 8) & 255, n & 255, 1];
  }
  const partes = color.match(/^rgb\((\d+) (\d+) (\d+) \/ ([\d.]+)\)$/);
  if (!partes) throw new Error(`No se entiende el color ${color}`);
  return partes.slice(1).map(Number) as Rgba;
}

const sobre = (color: Rgba, fondo: Rgba): Rgba => [
  ...([0, 1, 2].map((i) => color[i] * color[3] + fondo[i] * (1 - color[3])) as [number, number, number]),
  1,
];

function luminancia([r, g, b]: Rgba): number {
  const [x, y, z] = [r, g, b].map((canal) => {
    const v = canal / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * x + 0.7152 * y + 0.0722 * z;
}

function contraste(texto: string, relleno: string, fondo: string): number {
  const detras = sobre(leer(relleno), leer(fondo));
  const [clara, oscura] = [luminancia(sobre(leer(texto), detras)), luminancia(detras)].sort(
    (a, b) => b - a,
  );
  return (clara + 0.05) / (oscura + 0.05);
}

const TAREAS = [
  "cruce", "consolidar", "separar", "duplicados", "comparar", "unir", "limpiar", "revisar", "reglas",
];
const PAREJAS = [
  ["tinta", "relleno"],
  ["tenue", "relleno"],
  ["tenue", "fondo"],
  ["acento-oscuro", "relleno"],
  ["acento-oscuro", "acento-suave"],
  ["sobre-acento", "acento-solido"],
  ["sobre-acento", "acento-solido-activo"],
  ["fallo-oscuro", "relleno"],
  ["fallo-oscuro", "fallo-suave"],
  ["sobre-acento", "fallo-solido"],
  ["exito", "exito-suave"],
  ["alerta", "alerta-suave"],
] as const;

test.describe("contraste de los colores", () => {
  for (const tema of ["claro", "oscuro"]) {
    for (const tarea of TAREAS) {
      test(`${tarea}, en ${tema}`, () => {
        const deTarea = bloque(`[data-tarea="${tarea}"]`);
        if (tarea !== "cruce") expect(Object.keys(deTarea), "colores de la tarea").toHaveLength(5);
        const valores = { ...bloque("@theme"), ...deTarea };
        if (tema === "oscuro") {
          const oscura = bloque(`:root[data-tema="oscuro"] [data-tarea="${tarea}"]`);
          if (tarea !== "cruce") expect(Object.keys(oscura)).toHaveLength(5);
          Object.assign(valores, bloque(':root[data-tema="oscuro"]'), oscura);
        }
        const bajos = PAREJAS.flatMap(([texto, relleno]) => {
          const medida = contraste(valores[texto], valores[relleno], valores.superficie);
          return medida < 4.5 ? [`${texto} sobre ${relleno}: ${medida.toFixed(2)}`] : [];
        });
        expect(bajos).toEqual([]);
      });
    }
  }
});
