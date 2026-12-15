import { useId, type ReactNode } from "react";
import { NOMBRES_TRAMA, type TramaPendiente } from "../../tipos/reglas";
import { CLASE_CAMPO } from "./campos";

interface Props {
  /** «Celda con error», «Campo pendiente…». */
  etiqueta: string;
  trama: TramaPendiente;
  /** `#RRGGBB` */
  colorTrama: string;
  /** `#RRGGBB` */
  colorFondo: string;
  /** Sólo la marca de pendiente admite «Sin marca». */
  permitirNinguna?: boolean;
  onCambiar: (cambio: { trama: TramaPendiente; colorTrama: string; colorFondo: string }) => void;
}

const CLASE_COLOR = "h-8 w-10 shrink-0 cursor-pointer rounded border border-borde bg-elevada p-0.5";

/** El dibujo de una trama en un mosaico de 4×4 (o 2×2), aproximado al de Excel. */
function dibujo(trama: TramaPendiente, color: string): { lado: number; formas: ReactNode } {
  const punto = (x: number, y: number) => (
    <rect key={`${x}-${y}`} x={x} y={y} width={1} height={1} fill={color} />
  );
  const linea = (d: string, grosor: number) => (
    <path key={d} d={d} stroke={color} strokeWidth={grosor} fill="none" />
  );
  switch (trama) {
    case "gris_75":
      return { lado: 2, formas: [punto(0, 0), punto(1, 1), punto(1, 0)] };
    case "gris_50":
      return { lado: 2, formas: [punto(0, 0), punto(1, 1)] };
    case "gris_25":
      return { lado: 2, formas: [punto(0, 0)] };
    case "gris_12":
      return { lado: 4, formas: [punto(0, 0), punto(2, 2)] };
    case "gris_6":
      return { lado: 4, formas: [punto(0, 0)] };
    case "horizontal_gruesa":
      return { lado: 4, formas: <rect width={4} height={2} fill={color} /> };
    case "horizontal_fina":
      return { lado: 4, formas: <rect width={4} height={1} fill={color} /> };
    case "vertical_gruesa":
      return { lado: 4, formas: <rect width={2} height={4} fill={color} /> };
    case "vertical_fina":
      return { lado: 4, formas: <rect width={1} height={4} fill={color} /> };
    case "diagonal_baja_gruesa":
      return { lado: 4, formas: [linea("M-1 -1 L5 5 M-1 3 L1 5 M3 -1 L5 1", 1.6)] };
    case "diagonal_baja_fina":
      return { lado: 4, formas: [linea("M-1 -1 L5 5 M-1 3 L1 5 M3 -1 L5 1", 0.8)] };
    case "diagonal_sube_gruesa":
      return { lado: 4, formas: [linea("M-1 5 L5 -1 M-1 1 L1 -1 M3 5 L5 3", 1.6)] };
    case "diagonal_sube_fina":
      return { lado: 4, formas: [linea("M-1 5 L5 -1 M-1 1 L1 -1 M3 5 L5 3", 0.8)] };
    case "cuadricula_gruesa":
      return {
        lado: 4,
        formas: [
          <rect key="h" width={4} height={2} fill={color} />,
          <rect key="v" width={2} height={4} fill={color} />,
        ],
      };
    case "cuadricula_fina":
      return {
        lado: 4,
        formas: [
          <rect key="h" width={4} height={1} fill={color} />,
          <rect key="v" width={1} height={4} fill={color} />,
        ],
      };
    case "enrejado_grueso":
      return {
        lado: 4,
        formas: [
          linea("M-1 -1 L5 5 M-1 3 L1 5 M3 -1 L5 1", 1.6),
          linea("M-1 5 L5 -1 M-1 1 L1 -1 M3 5 L5 3", 1.6),
        ],
      };
    case "enrejado_fino":
      return {
        lado: 4,
        formas: [
          linea("M-1 -1 L5 5 M-1 3 L1 5 M3 -1 L5 1", 0.8),
          linea("M-1 5 L5 -1 M-1 1 L1 -1 M3 5 L5 3", 0.8),
        ],
      };
    default:
      return { lado: 4, formas: null };
  }
}

/** Cómo se verá la celda: el fondo y, encima, la trama repetida. Es aproximado. */
function Muestra({ trama, colorTrama, colorFondo }: Omit<Props, "etiqueta" | "onCambiar">) {
  const id = useId().replace(/:/g, "");
  const { lado, formas } = dibujo(trama, colorTrama);
  const conTrama = trama !== "solida" && trama !== "ninguna";
  return (
    <svg
      width={40}
      height={24}
      viewBox="0 0 20 12"
      aria-hidden="true"
      shapeRendering="crispEdges"
      className="shrink-0 rounded border border-borde"
    >
      {conTrama && (
        <defs>
          <pattern id={`trama-${id}`} width={lado} height={lado} patternUnits="userSpaceOnUse">
            {formas}
          </pattern>
        </defs>
      )}
      <rect width={20} height={12} fill={trama === "ninguna" ? "none" : colorFondo} />
      {conTrama && <rect width={20} height={12} fill={`url(#trama-${id})`} />}
    </svg>
  );
}

/** La trama, su color y el fondo de una celda que Excel pinta con formato condicional. */
export default function ElegirRelleno({
  etiqueta,
  trama,
  colorTrama,
  colorFondo,
  permitirNinguna = false,
  onCambiar,
}: Props) {
  const opciones = (Object.keys(NOMBRES_TRAMA) as TramaPendiente[]).filter(
    (opcion) => permitirNinguna || opcion !== "ninguna",
  );
  const cambiar = (cambio: Partial<Parameters<Props["onCambiar"]>[0]>) =>
    onCambiar({ trama, colorTrama, colorFondo, ...cambio });
  const sinMarca = trama === "ninguna";

  return (
    <fieldset className="grid gap-2">
      <legend className="text-[0.8125rem] font-medium text-tenue">{etiqueta}</legend>
      <div className="flex items-center gap-2">
        <Muestra trama={trama} colorTrama={colorTrama} colorFondo={colorFondo} />
        <select
          aria-label={`Trama: ${etiqueta}`}
          value={trama}
          onChange={(evento) => cambiar({ trama: evento.target.value as TramaPendiente })}
          className={`${CLASE_CAMPO} min-w-0 flex-1`}
        >
          {opciones.map((opcion) => (
            <option key={opcion} value={opcion}>
              {NOMBRES_TRAMA[opcion]}
            </option>
          ))}
        </select>
        {!sinMarca && trama !== "solida" && (
          <input
            type="color"
            aria-label={`Color de la trama: ${etiqueta}`}
            title="Color de la trama"
            value={colorTrama}
            onChange={(evento) => cambiar({ colorTrama: evento.target.value })}
            className={CLASE_COLOR}
          />
        )}
        {!sinMarca && (
          <input
            type="color"
            aria-label={`Color de fondo: ${etiqueta}`}
            title="Color de fondo"
            value={colorFondo}
            onChange={(evento) => cambiar({ colorFondo: evento.target.value })}
            className={CLASE_COLOR}
          />
        )}
      </div>
    </fieldset>
  );
}
