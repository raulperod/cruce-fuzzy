import type { OperadorCondicion, OperadorValor, Regla, TipoValor } from "../tipos/reglas";
import { plural } from "../servicios/formato";

const TIPOS: Record<Exclude<TipoValor, "lista">, string> = {
  entero: "número entero",
  decimal: "número con decimales",
  fecha: "fecha",
  hora: "hora",
};

const OPERADORES: Record<Exclude<OperadorValor, "entre">, string> = {
  mayor_que: "mayor que",
  menor_que: "menor que",
  mayor_o_igual: "mayor o igual que",
  menor_o_igual: "menor o igual que",
  igual_a: "igual a",
};

const CONDICIONES: Record<OperadorCondicion, string> = {
  igual_a: "es igual a",
  distinto_de: "es distinto de",
  vacia: "está vacía",
  no_vacia: "no está vacía",
};

const EFECTOS = {
  solo_si: "se llena sólo si",
  no_si: "no se llena si",
  obligatoria_si: "es obligatoria si",
};

function describirRegla(regla: Regla): string {
  if (regla.clase === "dependencia") {
    const condiciones = regla.condiciones.map(({ columna, operador, valor }) => {
      const texto = `${columna} ${CONDICIONES[operador]}`;
      return operador === "vacia" || operador === "no_vacia" ? texto : `${texto} «${valor ?? ""}»`;
    });
    return `${EFECTOS[regla.efecto]} ${condiciones.join(regla.combinar === "todas" ? " y " : " o ")}`;
  }
  if (regla.tipo === "lista") {
    return `lista de ${plural(regla.valores?.length ?? 0, "opción", "opciones")}`;
  }
  const operador = regla.operador ?? "mayor_o_igual";
  const limite =
    operador === "entre"
      ? `entre ${regla.valor_1} y ${regla.valor_2}`
      : `${OPERADORES[operador]} ${regla.valor_1}`;
  return `${TIPOS[regla.tipo]} ${limite}`;
}

/** Lo que lleva cada columna con reglas o de captura, en el orden del archivo. */
export function describirColumnas(
  columnas: string[],
  reglas: Regla[],
  columnasCaptura: string[],
): { columna: string; lleva: string[] }[] {
  return columnas
    .map((columna) => ({
      columna,
      lleva: [
        ...reglas.filter((regla) => regla.columna === columna).map(describirRegla),
        ...(columnasCaptura.includes(columna) ? ["columna de captura"] : []),
      ],
    }))
    .filter(({ lleva }) => lleva.length > 0);
}
