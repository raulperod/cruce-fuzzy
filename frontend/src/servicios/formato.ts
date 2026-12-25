/** Formateo de cifras como se escriben en México: coma para los miles y
 *  punto para los decimales («1,500 filas», «6.3 KB», «80.0 %»). Antes los
 *  porcentajes y tamaños forzaban la coma decimal, y junto a «1,500 filas» no
 *  se sabía si una coma separaba miles o decimales. */

const NUMEROS = new Intl.NumberFormat("es-MX");
const UN_DECIMAL = new Intl.NumberFormat("es-MX", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export function numero(valor: number): string {
  return NUMEROS.format(valor);
}

export function porcentaje(valor: number): string {
  return `${UN_DECIMAL.format(valor)} %`;
}

export function bytes(valor: number): string {
  if (valor < 1024) return `${valor} B`;
  if (valor < 1024 * 1024) return `${UN_DECIMAL.format(valor / 1024)} KB`;
  if (valor < 1024 ** 3) return `${UN_DECIMAL.format(valor / (1024 * 1024))} MB`;
  return `${UN_DECIMAL.format(valor / 1024 ** 3)} GB`;
}

/** «45 s», «12 min», «3 h 5 min», «2 días 4 h»: sin más detalle del que importa. */
export function tiempoLargo(segundos: number): string {
  if (segundos < 60) return `${Math.floor(segundos)} s`;
  const minutos = Math.floor(segundos / 60);
  if (minutos < 60) return `${minutos} min`;
  const horas = Math.floor(minutos / 60);
  if (horas < 24) return `${horas} h ${minutos % 60} min`;
  return `${plural(Math.floor(horas / 24), "día", "días")} ${horas % 24} h`;
}

export function duracion(segundos: number): string {
  if (segundos < 1) return "menos de 1 s";
  if (segundos < 60) return `${UN_DECIMAL.format(segundos)} s`;
  const minutos = Math.floor(segundos / 60);
  const resto = Math.round(segundos % 60);
  return `${minutos} min ${resto} s`;
}

/** El tipo de una columna como lo diría una persona, no como lo nombra polars. */
export function tipoLegible(tipo: string): string {
  if (/^(U?Int|Float|Decimal)/.test(tipo)) return "Número";
  if (tipo.startsWith("Datetime")) return "Fecha y hora";
  if (tipo === "Date") return "Fecha";
  if (tipo === "Time") return "Hora";
  if (tipo === "Boolean") return "Sí / no";
  if (tipo === "String" || tipo === "Utf8" || tipo.startsWith("Enum")) return "Texto";
  if (tipo === "Null") return "Vacía";
  return tipo;
}

const NOMBRES_DELIMITADOR: Record<string, string> = {
  ",": "separado por comas",
  ";": "separado por punto y coma",
  "	": "separado por tabuladores",
  "|": "separado por barras",
};

/** «separado por punto y coma» en vez de «delimitador «;»». */
export function delimitadorLegible(delimitador: string): string {
  return NOMBRES_DELIMITADOR[delimitador] ?? `separado por «${delimitador}»`;
}

const HORA = new Intl.DateTimeFormat("es-MX", { hour: "2-digit", minute: "2-digit" });
const DIA = new Intl.DateTimeFormat("es-MX", { day: "numeric", month: "short" });

/** «hoy, 13:33», «ayer, 09:05» o «28 sep, 13:33» a partir de «2026-09-28 13:33:33». */
export function momentoLegible(texto: string): string {
  const fecha = new Date(texto.replace(" ", "T"));
  if (Number.isNaN(fecha.getTime())) return texto;
  const hoy = new Date();
  const ayer = new Date(hoy);
  ayer.setDate(hoy.getDate() - 1);
  const mismoDia = (a: Date, b: Date) => a.toDateString() === b.toDateString();
  const dia = mismoDia(fecha, hoy) ? "hoy" : mismoDia(fecha, ayer) ? "ayer" : DIA.format(fecha);
  return `${dia}, ${HORA.format(fecha)}`;
}

/** «1 fila», «3 filas»: la cifra con la palabra en singular o plural. */
export function plural(cantidad: number, singular: string, varios: string): string {
  return `${numero(cantidad)} ${cantidad === 1 ? singular : varios}`;
}
