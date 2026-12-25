/** Umbral de similitud y opciones avanzadas (fórmula y limpieza), comunes al
 *  cruce y a «Encontrar duplicados». Cada tarea pone sus textos de ayuda y, si
 *  tiene, sus opciones propias dentro de las avanzadas (`extra`). */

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
import Plegable from "./Plegable";
import Tarjeta from "./Tarjeta";
import TarjetaOpcion from "./TarjetaOpcion";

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
const PISTA_AVANZADAS =
  "Los valores por defecto sirven para casi todos los padrones y listados de nombres.";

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
      <Tarjeta titulo="Cuánto deben parecerse" descripcion={descripcionUmbral}>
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
              className="cifra min-h-11 w-20 rounded-control border border-borde-fuerte bg-elevada px-2 py-1 text-right text-2xl font-semibold"
            />
            <span className="text-sm text-tenue">/ 100</span>
          </label>
        </div>
        <p className="pie mt-4">{ayudaUmbral}</p>
      </Tarjeta>

      <Plegable
        titulo="Opciones avanzadas"
        suelto
        abierto={avanzadas}
        onCambio={setAvanzadas}
        resumen={
          <>
            <span className="block">{resumenAvanzadas}</span>
            {!avanzadas && <span className="block">{PISTA_AVANZADAS}</span>}
          </>
        }
      >
          <Tarjeta
            titulo="Cómo se comparan los textos"
            descripcion="Cómo se mide el parecido entre dos textos."
          >
            <div
              role="radiogroup"
              aria-label="Cómo se comparan los textos"
              className="grid gap-2.5 md:grid-cols-2"
            >
              {ordenados.map((opcion) => (
                // El nombre interno (el de la biblioteca) no le dice nada a quien no es
                // técnico: sólo al pasar el puntero, para quien lo busque.
                <div key={opcion.nombre} title={`Nombre técnico: ${opcion.nombre}`} className="grid">
                  <TarjetaOpcion
                    grupo="algoritmo"
                    elegida={algoritmo === opcion.nombre}
                    onElegir={() => onAlgoritmo(opcion.nombre as Algoritmo)}
                    titulo={
                      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        {ALGORITMOS[opcion.nombre]?.titulo ?? opcion.nombre}
                        {opcion.nombre === RECOMENDADO && (
                          <Etiqueta tono="acento">Recomendado</Etiqueta>
                        )}
                      </span>
                    }
                  >
                    {opcion.descripcion}
                  </TarjetaOpcion>
                </div>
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
      </Plegable>
    </>
  );
}
