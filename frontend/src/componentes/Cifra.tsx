import type { ReactNode } from "react";

const TONOS = {
  neutro: "text-tinta",
  exito: "text-exito",
  alerta: "text-alerta",
  fallo: "text-fallo",
  acento: "text-acento",
};

interface Props {
  etiqueta: ReactNode;
  valor: ReactNode;
  /** Un dato pequeño al lado: el porcentaje, la unidad. */
  detalle?: ReactNode;
  tono?: keyof typeof TONOS;
}

/** Una cifra del resultado, en su propia tarjeta. */
export default function Cifra({ etiqueta, valor, detalle, tono = "neutro" }: Props) {
  return (
    <div className="rounded-tarjeta bg-superficie px-4 py-3.5">
      <p className="pie">{etiqueta}</p>
      <p className="mt-1 flex flex-wrap items-baseline gap-x-2">
        <span className={`cifra text-cifra leading-tight font-semibold ${TONOS[tono]}`}>
          {valor}
        </span>
        {detalle && <span className="pie">{detalle}</span>}
      </p>
    </div>
  );
}

/** Varias cifras pequeñas que describen una columna, dentro de una tarjeta. */
export function GrupoCifras({ children }: { children: ReactNode }) {
  return (
    <dl className="mt-4 grid grid-cols-3 gap-3 rounded-panel bg-relleno/60 px-4 py-3">
      {children}
    </dl>
  );
}

export function CifraCompacta({ etiqueta, valor, tono = "neutro" }: Omit<Props, "detalle">) {
  return (
    <div>
      <dt className="pie">{etiqueta}</dt>
      <dd className={`cifra text-xl font-semibold ${TONOS[tono]}`}>{valor}</dd>
    </div>
  );
}
