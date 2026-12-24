/** Umbral de similitud y opciones avanzadas (fórmula y limpieza), comunes al
 *  cruce y a «Encontrar duplicados». Cada tarea pone sus textos de ayuda y, si
 *  tiene, sus opciones propias dentro de las avanzadas (`extra`). */

import { CheckCircle2, ChevronDown } from "lucide-react";
import { type CSSProperties, type ReactNode, useEffect, useState } from "react";

import { api } from "../servicios/api";
import type {
  Algoritmo,
  ClaveLimpieza,
  Equivalencia,
  InfoAlgoritmo,
  OpcionesNormalizacion,
} from "../tipos/api";
import Abreviaturas from "./Abreviaturas";
import Etiqueta from "./Etiqueta";
import Interruptor from "./Interruptor";
import Tarjeta from "./Tarjeta";

export const NORMALIZACION: {
  clave: ClaveLimpieza;
  etiqueta: string;
  ayuda: string;
}[] = [
  {
    clave: "minusculas",
    etiqueta: "Pasar a minúsculas",
    ayuda: "«PÉREZ» y «pérez» se tratan igual",
  },
  {
    clave: "quitar_acentos",
    etiqueta: "Quitar acentos",
    ayuda: "«MUÑOZ» y «MUNOZ» se tratan igual",
  },
  {
    clave: "colapsar_espacios",
    etiqueta: "Unificar espacios",
    ayuda: "Se eliminan los espacios repetidos y los de los extremos",
  },
  {
    clave: "quitar_puntuacion",
    etiqueta: "Quitar signos de puntuación",
    ayuda: "«MARÍA-JOSÉ» se compara como «MARIA JOSE»",
  },
];

/** Nombres en el idioma de quien usa la herramienta. El nombre técnico se
 *  sigue mostrando en pequeño: es el que aparece en la documentación. */
export const ALGORITMOS: Record<string, { titulo: string; orden: number }> = {
  token_sort_ratio: { titulo: "Palabras en cualquier orden", orden: 0 },
  ratio: { titulo: "Texto exacto, carácter a carácter", orden: 1 },
  partial_ratio: { titulo: "Un texto contenido en otro", orden: 2 },
  token_set_ratio: { titulo: "Mismas palabras, sin contar repetidas", orden: 3 },
  WRatio: { titulo: "Combinación automática", orden: 4 },
};
export const RECOMENDADO = "token_sort_ratio";

interface Props {
  umbral: number;
  /** El umbral más bajo que admite la tarea (0 si no tiene). */
  minimo?: number;
  algoritmo: Algoritmo;
  normalizacion: OpcionesNormalizacion;
  onUmbral: (valor: number) => void;
  onAlgoritmo: (valor: Algoritmo) => void;
  onNormalizacion: (clave: ClaveLimpieza, valor: boolean) => void;
  onEquivalencias: (valor: Equivalencia[]) => void;
  /** Bajo el título del umbral. */
  descripcionUmbral: string;
  /** Bajo el deslizador: qué valor conviene. */
  ayudaUmbral: ReactNode;
  /** Bajo el título de la limpieza. */
  descripcionLimpieza: string;
  /** Opciones propias de la tarea, junto a la limpieza. */
  extra?: ReactNode;
  /** Lo que `extra` añade al resumen de las avanzadas plegadas. */
  resumenExtra?: string;
  /** `extra` no está en su valor por defecto: las avanzadas empiezan abiertas. */
  extraCambiado?: boolean;
}

// La lista de algoritmos no cambia mientras corre el servidor: se pide una vez por
// pestaña (antes, cada vez que se abría el paso en el cruce y en duplicados). Si falla,
// se olvida, para volver a pedirla la próxima vez.
let promesaAlgoritmos: Promise<InfoAlgoritmo[]> | null = null;
function algoritmosDisponibles(): Promise<InfoAlgoritmo[]> {
  promesaAlgoritmos ??= api.algoritmos().catch((error: unknown) => {
    promesaAlgoritmos = null;
    throw error;
  });
  return promesaAlgoritmos;
}

export default function OpcionesSimilitud({
  umbral,
  minimo = 0,
  algoritmo,
  normalizacion,
  onUmbral,
  onAlgoritmo,
  onNormalizacion,
  onEquivalencias,
  descripcionUmbral,
  ayudaUmbral,
  descripcionLimpieza,
  extra,
  resumenExtra,
  extraCambiado = false,
}: Props) {
  const [textoUmbral, setTextoUmbral] = useState(String(umbral));
  useEffect(() => {
    setTextoUmbral((actual) =>
      actual.trim() !== "" && Number(actual) === umbral ? actual : String(umbral),
    );
  }, [umbral]);
  const [algoritmos, setAlgoritmos] = useState<InfoAlgoritmo[]>([]);
  const abreviaturas = normalizacion.abreviaturas ?? false;
  const propias = normalizacion.equivalencias?.length ?? 0;
  const limpiezasActivas = NORMALIZACION.filter(({ clave }) => normalizacion[clave]).length;
  // Lo avanzado empieza plegado, salvo que ya se hubiera cambiado algo: en ese
  // caso se enseña, para que nadie olvide que lo tocó.
  const [avanzadas, setAvanzadas] = useState(
    () =>
      algoritmo !== RECOMENDADO ||
      extraCambiado ||
      limpiezasActivas < NORMALIZACION.length ||
      !abreviaturas ||
      propias > 0,
  );

  useEffect(() => {
    let vigente = true;
    algoritmosDisponibles()
      .then((lista) => {
        if (vigente) setAlgoritmos(lista);
      })
      .catch(() => {
        if (vigente) setAlgoritmos([]);
      });
    return () => {
      vigente = false;
    };
  }, []);

  const resumenAvanzadas = [
    ALGORITMOS[algoritmo]?.titulo ?? algoritmo,
    `limpieza ${limpiezasActivas === NORMALIZACION.length ? "completa" : `${limpiezasActivas} de ${NORMALIZACION.length}`}`,
    abreviaturas ? "con abreviaturas" : "sin abreviaturas",
    resumenExtra,
  ]
    .filter(Boolean)
    .join(" · ");
  const ordenados = [...algoritmos].sort(
    (a, b) => (ALGORITMOS[a.nombre]?.orden ?? 9) - (ALGORITMOS[b.nombre]?.orden ?? 9),
  );

  const limpieza = (
    <Tarjeta titulo="Limpieza previa" descripcion={descripcionLimpieza}>
      <div className="-my-3 divide-y divide-borde">
        {NORMALIZACION.map((opcion) => (
          <Interruptor
            key={opcion.clave}
            etiqueta={opcion.etiqueta}
            ayuda={opcion.ayuda}
            activo={normalizacion[opcion.clave]}
            onCambio={(valor) => onNormalizacion(opcion.clave, valor)}
          />
        ))}
      </div>
    </Tarjeta>
  );

  return (
    <>
      <Tarjeta titulo="Umbral mínimo de similitud" descripcion={descripcionUmbral}>
        <div className="flex items-center gap-6">
          <div className="min-w-0 flex-1">
            <input
              type="range"
              min={minimo}
              max={100}
              value={umbral}
              onChange={(evento) => onUmbral(Number(evento.target.value))}
              // El relleno va de la posición del mínimo a la del valor.
              style={{ "--valor": `${((umbral - minimo) * 100) / (100 - minimo)}%` } as CSSProperties}
              className="w-full"
              aria-label="Umbral de similitud"
            />
            <div className="pie mt-2 flex justify-between">
              <span>Más permisivo</span>
              <span>Más estricto</span>
            </div>
          </div>
          <label className="flex shrink-0 items-baseline gap-1">
            <input
              type="number"
              min={minimo}
              max={100}
              value={textoUmbral}
              // Se deja el campo vacío mientras se escribe: si se convirtiera a
              // número en cada tecla, borrar para escribir «80» dejaría un 0.
              onChange={(evento) => {
                const texto = evento.target.value;
                setTextoUmbral(texto);
                if (texto.trim() === "") return;
                // Mientras se escribe «70», el «7» intermedio no se aplica: se
                // queda en el campo y al salir vuelve al valor válido.
                const valor = Math.round(Number(texto));
                if (Number.isNaN(valor) || valor < minimo) return;
                onUmbral(Math.min(100, valor));
              }}
              onBlur={() => setTextoUmbral(String(umbral))}
              aria-label="Umbral exacto"
              className="cifra w-[4.5rem] rounded-(--radius-control) border border-borde bg-elevada px-2 py-1 text-right text-2xl font-semibold"
            />
            <span className="text-sm text-tenue">/ 100</span>
          </label>
        </div>
        <p className="pie mt-4">{ayudaUmbral}</p>
      </Tarjeta>

      <div className="rounded-(--radius-tarjeta) bg-superficie">
        <button
          type="button"
          aria-expanded={avanzadas}
          aria-controls="opciones-avanzadas"
          onClick={() => setAvanzadas((abierto) => !abierto)}
          className="pulsable pulsable-suave flex w-full items-center justify-between gap-4 rounded-(--radius-tarjeta) px-5 py-4 text-left"
        >
          <span className="min-w-0">
            <span className="titular block">Opciones avanzadas</span>
            <span className="pie mt-0.5 block truncate">{resumenAvanzadas}</span>
          </span>
          <ChevronDown
            size={18}
            aria-hidden
            className={`shrink-0 text-tenue transition-transform duration-500 ease-resorte ${avanzadas ? "rotate-180" : ""}`}
          />
        </button>
        {!avanzadas && (
          <p className="pie -mt-2 px-5 pb-4">
            Los valores por defecto sirven para casi todos los padrones y listados de nombres.
          </p>
        )}
      </div>

      {avanzadas && (
        <div id="opciones-avanzadas" className="desplegar flex flex-col gap-5">
          <Tarjeta
            titulo="Algoritmo de puntuación"
            descripcion="Cómo se mide el parecido entre dos textos."
          >
            <div
              role="radiogroup"
              aria-label="Algoritmo de puntuación"
              className="grid gap-2.5 md:grid-cols-2"
            >
              {ordenados.map((opcion) => (
                <OpcionTarjeta
                  key={opcion.nombre}
                  nombre="algoritmo"
                  elegida={algoritmo === opcion.nombre}
                  onElegir={() => onAlgoritmo(opcion.nombre as Algoritmo)}
                  titulo={ALGORITMOS[opcion.nombre]?.titulo ?? opcion.nombre}
                  tecnico={opcion.nombre}
                  recomendado={opcion.nombre === RECOMENDADO}
                  ayuda={opcion.descripcion}
                />
              ))}
            </div>
          </Tarjeta>

          {extra ? (
            <div className="grid gap-5 lg:grid-cols-2">
              {limpieza}
              {extra}
            </div>
          ) : (
            limpieza
          )}

          <Abreviaturas
            normalizacion={normalizacion}
            onActivar={(valor) => onNormalizacion("abreviaturas", valor)}
            onEquivalencias={onEquivalencias}
          />
        </div>
      )}
    </>
  );
}

/** Opción elegible con aspecto de tarjeta: toda la superficie es pulsable y
 *  la elegida se marca con el anillo de acento y una marca, no sólo con el
 *  punto de un botón de radio. */
export function OpcionTarjeta({
  nombre,
  elegida,
  onElegir,
  titulo,
  ayuda,
  tecnico,
  recomendado = false,
}: {
  nombre: string;
  elegida: boolean;
  onElegir: () => void;
  titulo: string;
  ayuda: string;
  /** Nombre interno (el de la biblioteca), en pequeño bajo el título. */
  tecnico?: string;
  recomendado?: boolean;
}) {
  return (
    <label
      // El nombre interno no le dice nada a quien no es técnico: sólo al pasar
      // el puntero, para quien lo busque.
      title={tecnico ? `Nombre técnico: ${tecnico}` : undefined}
      className={`pulsable pulsable-suave relative flex cursor-pointer rounded-xl p-3.5 pr-10 has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-acento/45 ${
        elegida
          ? "bg-acento-suave shadow-[inset_0_0_0_2px_var(--color-acento)]"
          : "bg-relleno/50 hover:bg-relleno"
      }`}
    >
      <input type="radio" name={nombre} checked={elegida} onChange={onElegir} className="sr-only" />
      <span className="min-w-0">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-semibold">{titulo}</span>
          {recomendado && <Etiqueta tono="acento">Recomendado</Etiqueta>}
        </span>
        <span className="pie mt-1 block leading-relaxed">{ayuda}</span>
      </span>
      {elegida && (
        <CheckCircle2
          size={18}
          aria-hidden
          className="desplegar absolute top-3.5 right-3.5 text-acento"
        />
      )}
    </label>
  );
}
