"""Planificador de las reglas de captura: de las reglas a fórmulas, colores y avisos.

Es una función pura: no abre ningún libro ni sabe de FastAPI. Devuelve, por cada
columna con reglas, lo que Excel necesita (la validación, las fórmulas del formato
condicional —error, bloqueo y campo pendiente— y sus rellenos); escribirlo en el
archivo es otro paso.

Las fórmulas son relativas a la primera fila de datos (la que sigue a los nombres), sin
«=» delante y con los nombres de función en inglés, que es como las guarda Excel.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from openpyxl.utils import get_column_letter

from errores import ConfiguracionInvalida
from modelos.reglas import Condicion, Presentacion, Regla, ReglaDependencia, ReglaValores

MAX_LONGITUD_FORMULA = 255
MAX_LONGITUD_MENSAJE = 225
TITULO_POR_DEFECTO = "Dato no permitido"
# Última columna de la hoja de listas: nunca se escribe ahí, así que siempre está vacía.
_CELDA_VACIA = "$XFD$1"

# Cada trama de la presentación con su ``patternType`` de Excel (el que entiende openpyxl).
TRAMAS_EXCEL: dict[str, str] = {
    "solida": "solid",
    "gris_75": "darkGray",
    "gris_50": "mediumGray",
    "gris_25": "lightGray",
    "gris_12": "gray125",
    "gris_6": "gray0625",
    "horizontal_gruesa": "darkHorizontal",
    "vertical_gruesa": "darkVertical",
    "diagonal_baja_gruesa": "darkDown",
    "diagonal_sube_gruesa": "darkUp",
    "cuadricula_gruesa": "darkGrid",
    "enrejado_grueso": "darkTrellis",
    "horizontal_fina": "lightHorizontal",
    "vertical_fina": "lightVertical",
    "diagonal_baja_fina": "lightDown",
    "diagonal_sube_fina": "lightUp",
    "cuadricula_fina": "lightGrid",
    "enrejado_fino": "lightTrellis",
}

_OPERADOR_EXCEL = {
    "entre": "between",
    "mayor_que": "greaterThan",
    "menor_que": "lessThan",
    "mayor_o_igual": "greaterThanOrEqual",
    "menor_o_igual": "lessThanOrEqual",
    "igual_a": "equal",
}
_SIGNO = {
    "mayor_que": ">",
    "menor_que": "<",
    "mayor_o_igual": ">=",
    "menor_o_igual": "<=",
    "igual_a": "=",
}
_TIPO_EXCEL: dict[str, Literal["whole", "decimal", "date", "time"]] = {
    "entero": "whole",
    "decimal": "decimal",
    "fecha": "date",
    "hora": "time",
}
_FRASE_OPERADOR = {
    "mayor_que": "mayor que",
    "menor_que": "menor que",
    "mayor_o_igual": "mayor o igual que",
    "menor_o_igual": "menor o igual que",
    "igual_a": "igual a",
}
_NOMBRE_DE_TIPO = {
    "entero": "un número entero",
    "decimal": "un número",
    "fecha": "una fecha",
    "hora": "una hora",
}


@dataclass(frozen=True)
class ValidacionPlan:
    tipo: Literal["list", "whole", "decimal", "date", "time", "custom"]
    operador: str | None
    formula1: str
    formula2: str | None
    # Falso si la columna depende de otra: con «omitir blancos» Excel dejaría escribir
    # cualquier cosa mientras la columna de la que depende estuviera vacía.
    permitir_blancos: bool
    titulo_error: str
    mensaje_error: str
    titulo_ayuda: str
    mensaje_ayuda: str


@dataclass(frozen=True)
class RellenoPlan:
    """Cómo se pinta una celda en el formato condicional: el ``patternType`` de Excel
    y los dos colores, ``RRGGBB`` sin «#» y en mayúscula (con ``solid`` sólo cuenta
    el fondo)."""

    tipo: str
    color_trama: str
    color_fondo: str


@dataclass(frozen=True)
class ColumnaPlan:
    indice: int
    letra: str
    validacion: ValidacionPlan | None
    formula_error: str | None
    formula_bloqueada: str | None
    formula_pendiente: str | None
    relleno_error: RellenoPlan
    relleno_bloqueada: RellenoPlan
    relleno_pendiente: RellenoPlan | None


@dataclass(frozen=True)
class PlanReglas:
    columnas: list[ColumnaPlan]
    listas: list[list[str]]
    reglas: int
    columnas_con_reglas: int
    avisos: list[str]


def _numero(valor: float) -> str:
    """Un número tal como se escribe en una fórmula: sin «.0» ni notación científica."""
    if valor == int(valor):
        return str(int(valor))
    return format(Decimal(repr(valor)), "f")


def _texto(valor: str) -> str:
    return '"' + valor.replace('"', '""') + '"'


def _hoja(nombre: str) -> str:
    return "'" + nombre.replace("'", "''") + "'"


def _color(color: str) -> str:
    return color.lstrip("#").upper()


def _rellenos(p: Presentacion) -> tuple[RellenoPlan, RellenoPlan, RellenoPlan | None]:
    """Los rellenos del error, del bloqueo y del campo pendiente (``None`` sin marca)."""
    pendiente = (
        None
        if p.trama_pendiente == "ninguna"
        else RellenoPlan(
            TRAMAS_EXCEL[p.trama_pendiente],
            _color(p.color_trama_pendiente),
            _color(p.color_pendiente),
        )
    )
    return (
        RellenoPlan(
            TRAMAS_EXCEL[p.trama_error], _color(p.color_trama_error), _color(p.color_error)
        ),
        RellenoPlan(
            TRAMAS_EXCEL[p.trama_bloqueada],
            _color(p.color_trama_bloqueada),
            _color(p.color_bloqueada),
        ),
        pendiente,
    )


def _posicion(cabeceras: Sequence[str], nombre: str, contexto: str) -> int:
    """Posición (base 1) de la primera columna con ese nombre."""
    try:
        return list(cabeceras).index(nombre) + 1
    except ValueError:
        raise ConfiguracionInvalida(
            f"{contexto} nombra la columna «{nombre}», que no está en el archivo. "
            "Elija una de las columnas del archivo."
        ) from None


def _condicion(c: Condicion, letra: str, primera_fila: int) -> str:
    referencia = f"${letra}{primera_fila}"
    if c.operador == "igual_a":
        return f'{referencia}&""={_texto(c.valor or "")}'
    if c.operador == "distinto_de":
        return f'{referencia}&""<>{_texto(c.valor or "")}'
    if c.operador == "vacia":
        return f'{referencia}=""'
    return f'{referencia}<>""'


def _frase_condicion(c: Condicion) -> str:
    nombre = f'"{c.columna}"'
    if c.operador == "igual_a":
        return f'{nombre} es "{c.valor}"'
    if c.operador == "distinto_de":
        return f'{nombre} no es "{c.valor}"'
    if c.operador == "vacia":
        return f"{nombre} está vacía"
    return f"{nombre} tiene algo escrito"


def _frase_regla(regla: ReglaDependencia) -> str:
    union = " y " if regla.combinar == "todas" else " o "
    return union.join(_frase_condicion(c) for c in regla.condiciones)


def _comparacion(regla: ReglaValores, celda: str) -> str:
    minimo, maximo = regla.limites_excel()
    assert regla.operador is not None
    if regla.operador == "entre":
        assert maximo is not None
        return f"AND({celda}>={_numero(minimo)},{celda}<={_numero(maximo)})"
    return f"{celda}{_SIGNO[regla.operador]}{_numero(minimo)}"


def _condiciones_numero(regla: ReglaValores, celda: str) -> list[str]:
    partes = [f"ISNUMBER({celda})"]
    if regla.tipo == "entero":
        partes.append(f"{celda}=INT({celda})")
    partes.append(_comparacion(regla, celda))
    return partes


def _mensaje_por_defecto(regla: Regla) -> str:
    if isinstance(regla, ReglaDependencia):
        frase = _frase_regla(regla)
        if regla.efecto == "solo_si":
            return f"Esta columna sólo se puede llenar si {frase}."
        if regla.efecto == "no_si":
            return f"Esta columna no se puede llenar si {frase}."
        return f"Esta columna tiene que llenarse si {frase}."
    if regla.tipo == "lista":
        return "Escriba una de las opciones de la lista."
    assert regla.operador is not None and regla.valor_1 is not None
    if regla.operador == "entre":
        condicion = f"entre {regla.valor_1} y {regla.valor_2}"
    else:
        condicion = f"{_FRASE_OPERADOR[regla.operador]} {regla.valor_1}"
    return f"Escriba {_NOMBRE_DE_TIPO[regla.tipo]} {condicion}."


def _recortar(texto: str, limite: int = MAX_LONGITUD_MENSAJE) -> str:
    """Corta un mensaje que no cabe en Excel por el final de una palabra, con «…»."""
    if len(texto) <= limite:
        return texto
    cortado = texto[: limite - 1]
    if texto[limite - 1] != " " and " " in cortado:
        cortado = cortado.rsplit(" ", 1)[0]
    return cortado.rstrip(" ,;:") + "…"


def _mensaje_compuesto(elegida: Regla, dependencias: list[ReglaDependencia]) -> str:
    """El aviso por defecto de la regla elegida. Si es la de valores y la columna
    tiene además «sólo si» o «no si», se añaden esas frases: el aviso de Excel es
    uno por celda, y sólo con el de la lista no se entendería un rechazo porque
    otra columna está vacía."""
    partes = [_mensaje_por_defecto(elegida)]
    if isinstance(elegida, ReglaValores):
        partes += [_mensaje_por_defecto(r) for r in dependencias if r.efecto != "obligatoria_si"]
    return _recortar(" ".join(partes))


def _comprobar_longitud(formula: str | None, nombre: str) -> None:
    if formula is not None and len(formula) > MAX_LONGITUD_FORMULA:
        raise ConfiguracionInvalida(
            f"Las reglas de la columna «{nombre}» son demasiado largas para Excel: la "
            f"fórmula tiene {len(formula)} caracteres y el máximo es {MAX_LONGITUD_FORMULA}. "
            "Quite condiciones de esa columna o repártalas entre otras reglas."
        )


def _planificar_columna(
    indice: int,
    reglas: list[Regla],
    cabeceras: Sequence[str],
    hoja_listas: str,
    rango_lista: str | None,
    avisos: list[str],
    primera_fila: int,
) -> ColumnaPlan:
    letra = get_column_letter(indice)
    nombre = cabeceras[indice - 1]
    celda = f"{letra}{primera_fila}"
    valores = next((r for r in reglas if isinstance(r, ReglaValores)), None)
    dependencias = [r for r in reglas if isinstance(r, ReglaDependencia)]

    def formula_de(regla: ReglaDependencia) -> str:
        condiciones = ",".join(
            _condicion(c, get_column_letter(_posicion(cabeceras, c.columna, "")), primera_fila)
            for c in regla.condiciones
        )
        return f"{'AND' if regla.combinar == 'todas' else 'OR'}({condiciones})"

    solo_si = [formula_de(r) for r in dependencias if r.efecto == "solo_si"]
    no_si = [formula_de(r) for r in dependencias if r.efecto == "no_si"]
    obligatorias = [formula_de(r) for r in dependencias if r.efecto == "obligatoria_si"]

    partes = list(solo_si)
    if no_si:
        partes.append(f"NOT(OR({','.join(no_si)}))")
    habilitada: str | None = None
    if partes:
        habilitada = partes[0] if len(partes) == 1 else f"AND({','.join(partes)})"

    # Qué regla da el mensaje: la primera que valida; si ninguna, la primera a secas.
    validan = [
        r for r in reglas if not (isinstance(r, ReglaDependencia) and r.efecto == "obligatoria_si")
    ]
    elegida = validan[0] if validan else reglas[0]
    primera = reglas[0]
    presentacion = elegida.presentacion

    validacion: ValidacionPlan | None = None
    violacion: str | None = None
    if valores is not None or habilitada is not None:
        tipo: Literal["list", "whole", "decimal", "date", "time", "custom"]
        operador: str | None = None
        formula2: str | None = None
        if valores is None:
            assert habilitada is not None
            tipo, formula1 = "custom", habilitada
        elif valores.tipo == "lista":
            assert rango_lista is not None
            # Comparación exacta: COUNTIF leería «<18» o «*» como criterio, no como texto.
            violacion = f'SUMPRODUCT(--({rango_lista}&""={celda}&""))=0'
            tipo = "list"
            formula1 = rango_lista
            if habilitada is not None:
                vacia = f"{_hoja(hoja_listas)}!{_CELDA_VACIA}"
                formula1 = f"IF({habilitada},{rango_lista},{vacia})"
        else:
            # IF y no AND a secas: AND no corta, y INT("abc") daría error en todo el formato.
            resto = ",".join(_condiciones_numero(valores, celda)[1:])
            violacion = f"NOT(IF(ISNUMBER({celda}),AND({resto}),FALSE))"
            if habilitada is None:
                minimo, maximo = valores.limites_excel()
                assert valores.operador is not None
                tipo = _TIPO_EXCEL[valores.tipo]
                operador = _OPERADOR_EXCEL[valores.operador]
                formula1 = _numero(minimo)
                formula2 = _numero(maximo) if maximo is not None else None
            else:
                tipo = "custom"
                formula1 = f"AND({','.join([habilitada, *_condiciones_numero(valores, celda)])})"
        validacion = ValidacionPlan(
            tipo=tipo,
            operador=operador,
            formula1=formula1,
            formula2=formula2,
            permitir_blancos=habilitada is None,
            titulo_error=presentacion.titulo_error or TITULO_POR_DEFECTO,
            mensaje_error=(
                presentacion.mensaje_error[:MAX_LONGITUD_MENSAJE]
                or _mensaje_compuesto(elegida, dependencias)
            ),
            titulo_ayuda=presentacion.titulo_ayuda,
            mensaje_ayuda=presentacion.mensaje_ayuda,
        )

    formula_bloqueada = f"NOT({habilitada})" if habilitada is not None else None
    condiciones_error: list[str] = []
    if formula_bloqueada is not None:
        condiciones_error.append(f'AND({formula_bloqueada},{celda}<>"")')
    if obligatorias:
        condiciones_error.append(f'AND(OR({",".join(obligatorias)}),{celda}="")')
    if violacion is not None:
        condiciones_error.append(f'AND({celda}<>"",{violacion})')
    formula_error = f"OR({','.join(condiciones_error)})" if condiciones_error else None

    relleno_error, relleno_bloqueada, relleno_pendiente = _rellenos(primera.presentacion)
    # LEN y no ISBLANK: una celda con "" (de una fórmula o pegada) también está pendiente.
    # Con «obligatoria si», sólo lo está cuando es obligatoria: la marca no debe señalar las
    # opcionales (y la obligatoria vacía la tapa el error, que va antes).
    formula_pendiente: str | None = None
    if relleno_pendiente is not None:
        formula_pendiente = f"LEN({celda})=0"
        if obligatorias:
            formula_pendiente = f"AND({formula_pendiente},OR({','.join(obligatorias)}))"

    for formula in (
        formula_error,
        formula_bloqueada,
        formula_pendiente,
        validacion.formula1 if validacion else None,
        validacion.formula2 if validacion else None,
    ):
        _comprobar_longitud(formula, nombre)

    for regla in reglas:
        if isinstance(regla, ReglaDependencia) and regla.efecto == "obligatoria_si":
            avisos.append(
                f"La regla «obligatoria» de la columna «{nombre}» sólo pinta la celda cuando "
                "queda vacía: Excel no avisa de una celda que nadie toca, así que su mensaje "
                "no se usará."
            )
        elif regla is not elegida and _tiene_mensajes(regla):
            avisos.append(
                f"La columna «{nombre}» tiene varias reglas y Excel sólo muestra un mensaje "
                "por columna: se usa el de la primera, y el de otra regla no se usará."
            )

    return ColumnaPlan(
        indice=indice,
        letra=letra,
        validacion=validacion,
        formula_error=formula_error,
        formula_bloqueada=formula_bloqueada,
        formula_pendiente=formula_pendiente,
        relleno_error=relleno_error,
        relleno_bloqueada=relleno_bloqueada,
        relleno_pendiente=relleno_pendiente,
    )


def _tiene_mensajes(regla: Regla) -> bool:
    p = regla.presentacion
    return bool(p.titulo_error or p.mensaje_error or p.titulo_ayuda or p.mensaje_ayuda)


_NOMBRE_DE_TIPO_GUARDADO = (
    ("Date", "fechas"),
    ("Time", "horas"),
    ("Float", "números con decimales"),
    ("Decimal", "números con decimales"),
)


def _guarda(tipo: str) -> str | None:
    """Qué guarda una columna, según su tipo de polars, si «igual a» no le sirve."""
    return next(
        (nombre for prefijo, nombre in _NOMBRE_DE_TIPO_GUARDADO if tipo.startswith(prefijo)), None
    )


def avisos_por_tipos(reglas: Sequence[Regla], tipos: Mapping[str, str], es_csv: bool) -> list[str]:
    """Avisos de lo que Excel hará distinto de lo que se espera por el tipo de los datos.

    ``tipos`` es el de polars de cada columna (como lo da la lectura). Un ``.csv``
    se lee entero como texto: una regla de número, fecha u hora pintaría de rojo los
    valores que ya hay, porque Excel no los ve como números. Y «igual a» o «distinto
    de» comparan el texto de la celda: una fecha es para Excel un número de serie y
    un decimal se escribe con el separador decimal del equipo (punto o coma), así que
    «2026-01-31» o «2.5» pueden no coincidir.
    """
    avisos: list[str] = []
    for regla in reglas:
        if es_csv and isinstance(regla, ReglaValores) and regla.tipo != "lista":
            avisos.append(
                f"La columna «{regla.columna}» viene de un .csv, que se lee como texto: Excel "
                "pintará de rojo los valores que ya tiene aunque sean correctos, porque no los "
                "ve como números, fechas u horas. Lo que se escriba después sí se comprueba bien."
            )
        if isinstance(regla, ReglaDependencia):
            for condicion in regla.condiciones:
                guarda = _guarda(tipos.get(condicion.columna, ""))
                if guarda and condicion.operador in ("igual_a", "distinto_de"):
                    como = (
                        "se compara como texto con el separador decimal del equipo (punto o "
                        f"coma), así que «{condicion.valor}» puede no coincidir"
                        if guarda == "números con decimales"
                        else "Excel los compara como texto: no coincidirán"
                    )
                    avisos.append(
                        f"Una regla de la columna «{regla.columna}» compara «{condicion.columna}» "
                        f"con «{condicion.valor}», pero «{condicion.columna}» guarda {guarda} y "
                        f"{como}. Use «está vacía» o «no está vacía», o una columna de texto."
                    )
    return avisos


def planificar(
    reglas: Sequence[Regla],
    cabeceras: Sequence[str],
    hoja_listas: str,
    *,
    fila_cabecera: int = 1,
) -> PlanReglas:
    """Traduce las reglas a lo que hay que escribir en Excel, o explica por qué no se puede."""
    por_columna: dict[int, list[Regla]] = {}
    for regla in reglas:
        contexto = f"Una regla de la columna «{regla.columna}»"
        indice = _posicion(cabeceras, regla.columna, contexto)
        if isinstance(regla, ReglaDependencia):
            for condicion in regla.condiciones:
                otra = _posicion(cabeceras, condicion.columna, contexto)
                if otra == indice:
                    raise ConfiguracionInvalida(
                        f"La columna «{regla.columna}» no puede depender de ella misma. "
                        "Elija otra columna en la condición."
                    )
        grupo = por_columna.setdefault(indice, [])
        if isinstance(regla, ReglaValores):
            if any(isinstance(r, ReglaValores) for r in grupo):
                raise ConfiguracionInvalida(
                    f"La columna «{regla.columna}» tiene más de una regla de valores. "
                    "Deje sólo una."
                )
            grupo.insert(0, regla)  # la de valores va siempre primera
        else:
            grupo.append(regla)

    listas: list[list[str]] = []
    avisos: list[str] = []
    columnas: list[ColumnaPlan] = []
    for indice in sorted(por_columna):
        grupo = por_columna[indice]
        rango: str | None = None
        primera = grupo[0]
        if isinstance(primera, ReglaValores) and primera.tipo == "lista":
            assert primera.valores is not None
            listas.append(list(primera.valores))
            letra_lista = get_column_letter(len(listas))
            rango = f"{_hoja(hoja_listas)}!${letra_lista}$1:${letra_lista}${len(primera.valores)}"
        columnas.append(
            _planificar_columna(
                indice, grupo, cabeceras, hoja_listas, rango, avisos, fila_cabecera + 1
            )
        )

    return PlanReglas(
        columnas=columnas,
        listas=listas,
        reglas=len(reglas),
        columnas_con_reglas=len(columnas),
        avisos=avisos,
    )
