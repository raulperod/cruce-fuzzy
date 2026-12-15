//! Escritor `.xlsx` de CRUCE_FUZZY.
//!
//! Recibe cada hoja entera como flujo Arrow (`__arrow_c_stream__` de polars) y la escribe en
//! Rust con `rust_xlsxwriter`, sin que ninguna celda pase por Python. Escribe lo mismo que
//! `_escribir_hoja` de `servicios/generacion_salida.py` con xlsxwriter: cabecera en negrita con
//! fondo `#EEF2F7` y borde fino, la fila 1 fija, autofiltro, los anchos que da Python, las filas
//! sombreadas con fondo `#F2F2F2` y las fechas con `yyyy-mm-dd`.
//!
//! Los errores nunca llevan datos: sólo el tipo Arrow o la clase de valor.

use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use arrow_array::cast::AsArray;
use arrow_array::types::{
    Float32Type, Float64Type, Int16Type, Int32Type, Int64Type, Int8Type, TimestampMicrosecondType,
    TimestampMillisecondType, TimestampNanosecondType, TimestampSecondType, UInt16Type, UInt32Type,
    UInt64Type, UInt8Type,
};
use arrow_array::{Array, RecordBatch};
use arrow_schema::{DataType, Schema, TimeUnit};
use pyo3::create_exception;
use pyo3::exceptions::PyException;
use pyo3::prelude::*;
use pyo3_arrow::{PyArrayReader, PyRecordBatchReader};
use rust_xlsxwriter::{Format, FormatBorder, Workbook, Worksheet, XlsxError};

/// El máximo de caracteres de una celda de Excel.
const MAX_CARACTERES_CELDA: usize = 32_767;
/// Microsegundos de un día.
const MICROS_DIA: i64 = 86_400_000_000;
/// Días del 1899-12-31 (el origen de xlsxwriter) al 1970-01-01 (el de Arrow).
const DIAS_HASTA_1970: i64 = 25_568;

/// Una hoja lista para escribir, ya fuera de Python.
pub struct HojaArrow {
    pub nombre: String,
    pub esquema: Arc<Schema>,
    pub lotes: Vec<RecordBatch>,
    /// Una por fila: si lleva el fondo de grupo. `None`, ninguna.
    pub sombreado: Option<Vec<bool>>,
    /// Uno por columna.
    pub anchos: Vec<f64>,
}

#[derive(Debug)]
pub enum ErrorEscritura {
    /// Una columna de un tipo que este escritor no sabe escribir (el tipo Arrow, sin datos).
    TipoNoAdmitido(String),
    /// Un valor que no se puede escribir (la clase de valor, sin el valor).
    ValorNoAdmitido(String),
    /// Lo pedido no cuadra (anchos o sombreado de otra longitud, un límite de Excel…).
    NoAdmitido(String),
    /// El disco.
    Disco(std::io::Error),
}

impl From<XlsxError> for ErrorEscritura {
    fn from(error: XlsxError) -> Self {
        match error {
            XlsxError::IoError(error) => ErrorEscritura::Disco(error),
            otro => ErrorEscritura::NoAdmitido(otro.to_string()),
        }
    }
}

/// El nombre de un tipo Arrow para los mensajes, como lo diría polars cuando se puede. De los
/// tipos anidados sólo la clase: sus campos llevan nombres que pueden ser del usuario.
fn nombre_tipo(tipo: &DataType) -> String {
    fn unidad(u: &TimeUnit) -> &'static str {
        match u {
            TimeUnit::Second => "s",
            TimeUnit::Millisecond => "ms",
            TimeUnit::Microsecond => "µs",
            TimeUnit::Nanosecond => "ns",
        }
    }
    match tipo {
        DataType::Duration(u) => format!("duration[{}]", unidad(u)),
        DataType::Timestamp(u, Some(zona)) => format!("datetime[{}, {zona}]", unidad(u)),
        DataType::Timestamp(u, None) => format!("datetime[{}]", unidad(u)),
        DataType::Time32(u) | DataType::Time64(u) => format!("time[{}]", unidad(u)),
        DataType::List(_)
        | DataType::LargeList(_)
        | DataType::ListView(_)
        | DataType::LargeListView(_)
        | DataType::FixedSizeList(_, _) => "list".into(),
        DataType::Struct(_) => "struct".into(),
        DataType::Map(_, _) => "map".into(),
        DataType::Union(_, _) => "union".into(),
        DataType::Dictionary(_, _) => "dictionary".into(),
        DataType::RunEndEncoded(_, _) => "run_end_encoded".into(),
        otro => otro.to_string().to_lowercase(),
    }
}

/// Excel serial de una fecha con hora, como `_datetime_to_excel_datetime` de xlsxwriter.
fn serial_de_micros(micros: i64) -> f64 {
    let dias = micros.div_euclid(MICROS_DIA) + DIAS_HASTA_1970;
    let resto = micros.rem_euclid(MICROS_DIA);
    let segundos = (resto / 1_000_000) as f64;
    let microsegundos = (resto % 1_000_000) as f64;
    let mut serial = dias as f64 + (segundos + microsegundos / 1e6) / 86_400.0;
    // xlsxwriter resta un día a las fechas con hora del 1900-01-01.
    if dias == 1 {
        serial -= 1.0;
    }
    // Excel cuenta 1900 como bisiesto.
    if serial > 59.0 {
        serial += 1.0;
    }
    serial
}

fn serial_de_dias(dias_desde_1970: i32) -> f64 {
    let serial = (i64::from(dias_desde_1970) + DIAS_HASTA_1970) as f64;
    if serial > 59.0 {
        serial + 1.0
    } else {
        serial
    }
}

fn a_micros(valor: i64, unidad: &TimeUnit) -> Result<i64, ErrorEscritura> {
    let micros = match unidad {
        TimeUnit::Second => valor.checked_mul(1_000_000),
        TimeUnit::Millisecond => valor.checked_mul(1_000),
        TimeUnit::Microsecond => Some(valor),
        // Python (y xlsxwriter) no tienen nanosegundos: se cortan como al pasar a datetime.
        TimeUnit::Nanosecond => Some(valor.div_euclid(1_000)),
    };
    micros.ok_or_else(|| ErrorEscritura::ValorNoAdmitido("fecha fuera de rango".into()))
}

/// Corta un texto a lo que admite una celda: 32 767 caracteres, como xlsxwriter (que cuenta
/// puntos de código). Excel cuenta unidades UTF-16 y `rust_xlsxwriter` rechaza más de 32 767:
/// si aun así no cabe (caracteres fuera del plano básico), se corta un poco más.
fn cortar(texto: &str) -> &str {
    if texto.len() <= MAX_CARACTERES_CELDA {
        return texto;
    }
    let mut fin = texto.len();
    if let Some((posicion, _)) = texto.char_indices().nth(MAX_CARACTERES_CELDA) {
        fin = posicion;
    }
    let mut utf16 = 0;
    for (posicion, caracter) in texto[..fin].char_indices() {
        utf16 += caracter.len_utf16();
        if utf16 > MAX_CARACTERES_CELDA {
            fin = posicion;
            break;
        }
    }
    &texto[..fin]
}

/// Cómo leer cada columna de un lote, decidido una vez por lote y no por celda.
enum Columna<'a> {
    Nula,
    Texto(Box<dyn Fn(usize) -> &'a str + 'a>),
    Numero(Box<dyn Fn(usize) -> f64 + 'a>),
    Decimal(Box<dyn Fn(usize) -> f64 + 'a>),
    Booleano(&'a arrow_array::BooleanArray),
    Fecha(Box<dyn Fn(usize) -> Result<f64, ErrorEscritura> + 'a>),
}

impl Columna<'_> {
    fn es_fecha(&self) -> bool {
        matches!(self, Columna::Fecha(_))
    }
}

/// Comprueba que el tipo se admite, sin mirar datos (antes de crear nada).
fn comprobar_tipo(tipo: &DataType) -> Result<(), ErrorEscritura> {
    match tipo {
        DataType::Null
        | DataType::Utf8
        | DataType::LargeUtf8
        | DataType::Utf8View
        | DataType::Int8
        | DataType::Int16
        | DataType::Int32
        | DataType::Int64
        | DataType::UInt8
        | DataType::UInt16
        | DataType::UInt32
        | DataType::UInt64
        | DataType::Float32
        | DataType::Float64
        | DataType::Boolean
        | DataType::Date32
        | DataType::Timestamp(_, None) => Ok(()),
        otro => Err(ErrorEscritura::TipoNoAdmitido(nombre_tipo(otro))),
    }
}

fn columna(datos: &dyn Array) -> Result<Columna<'_>, ErrorEscritura> {
    macro_rules! numero {
        ($tipo:ty) => {{
            let valores = datos.as_primitive::<$tipo>();
            Columna::Numero(Box::new(move |i| valores.value(i) as f64))
        }};
    }
    macro_rules! momento {
        ($tipo:ty, $unidad:expr) => {{
            let valores = datos.as_primitive::<$tipo>();
            Columna::Fecha(Box::new(move |i| {
                a_micros(valores.value(i), &$unidad).map(serial_de_micros)
            }))
        }};
    }
    Ok(match datos.data_type() {
        DataType::Null => Columna::Nula,
        DataType::Utf8 => {
            let valores = datos.as_string::<i32>();
            Columna::Texto(Box::new(move |i| valores.value(i)))
        }
        DataType::LargeUtf8 => {
            let valores = datos.as_string::<i64>();
            Columna::Texto(Box::new(move |i| valores.value(i)))
        }
        DataType::Utf8View => {
            let valores = datos.as_string_view();
            Columna::Texto(Box::new(move |i| valores.value(i)))
        }
        DataType::Int8 => numero!(Int8Type),
        DataType::Int16 => numero!(Int16Type),
        DataType::Int32 => numero!(Int32Type),
        DataType::Int64 => numero!(Int64Type),
        DataType::UInt8 => numero!(UInt8Type),
        DataType::UInt16 => numero!(UInt16Type),
        DataType::UInt32 => numero!(UInt32Type),
        DataType::UInt64 => numero!(UInt64Type),
        DataType::Float32 => {
            let valores = datos.as_primitive::<Float32Type>();
            Columna::Decimal(Box::new(move |i| f64::from(valores.value(i))))
        }
        DataType::Float64 => {
            let valores = datos.as_primitive::<Float64Type>();
            Columna::Decimal(Box::new(move |i| valores.value(i)))
        }
        DataType::Boolean => Columna::Booleano(datos.as_boolean()),
        DataType::Date32 => {
            let valores = datos.as_primitive::<arrow_array::types::Date32Type>();
            Columna::Fecha(Box::new(move |i| Ok(serial_de_dias(valores.value(i)))))
        }
        DataType::Timestamp(TimeUnit::Second, None) => {
            momento!(TimestampSecondType, TimeUnit::Second)
        }
        DataType::Timestamp(TimeUnit::Millisecond, None) => {
            momento!(TimestampMillisecondType, TimeUnit::Millisecond)
        }
        DataType::Timestamp(TimeUnit::Microsecond, None) => {
            momento!(TimestampMicrosecondType, TimeUnit::Microsecond)
        }
        DataType::Timestamp(TimeUnit::Nanosecond, None) => {
            momento!(TimestampNanosecondType, TimeUnit::Nanosecond)
        }
        otro => return Err(ErrorEscritura::TipoNoAdmitido(nombre_tipo(otro))),
    })
}

/// Los formatos de una hoja, los mismos que crea `_escribir_hoja`.
struct Formatos {
    cabecera: Format,
    grupo: Format,
    grupo_fecha: Format,
    fecha: Format,
}

impl Formatos {
    fn nuevos() -> Self {
        Formatos {
            cabecera: Format::new()
                .set_bold()
                .set_background_color("#EEF2F7")
                .set_border(FormatBorder::Thin),
            grupo: Format::new().set_background_color("#F2F2F2"),
            grupo_fecha: Format::new()
                .set_background_color("#F2F2F2")
                .set_num_format("yyyy-mm-dd"),
            // El `default_date_format` del libro de xlsxwriter.
            fecha: Format::new().set_num_format("yyyy-mm-dd"),
        }
    }
}

/// Una celda. Como xlsxwriter: en una fila sombreada, un nulo o un texto vacío dejan una celda
/// en blanco con el fondo; en una sin sombra, nada.
fn escribir_celda(
    hoja: &mut Worksheet,
    (fila, columna_xlsx): (u32, u16),
    datos: &dyn Array,
    lector: &Columna<'_>,
    i: usize,
    sombra: Option<&Format>,
    formatos: &Formatos,
) -> Result<(), ErrorEscritura> {
    if datos.is_null(i) || matches!(lector, Columna::Nula) {
        if let Some(formato) = sombra {
            hoja.write_blank(fila, columna_xlsx, formato)?;
        }
        return Ok(());
    }
    match lector {
        Columna::Nula => {}
        Columna::Texto(valor) => {
            // Siempre como texto: nunca fórmula, número ni enlace.
            let texto = cortar(valor(i));
            match sombra {
                Some(formato) => {
                    hoja.write_string_with_format(fila, columna_xlsx, texto, formato)?
                }
                None => hoja.write_string(fila, columna_xlsx, texto)?,
            };
        }
        Columna::Numero(valor) => {
            escribir_numero(hoja, fila, columna_xlsx, valor(i), sombra)?;
        }
        Columna::Decimal(valor) => {
            let numero = valor(i);
            if !numero.is_finite() {
                return Err(ErrorEscritura::ValorNoAdmitido("decimal no finito".into()));
            }
            escribir_numero(hoja, fila, columna_xlsx, numero, sombra)?;
        }
        Columna::Booleano(valores) => {
            let valor = valores.value(i);
            match sombra {
                Some(formato) => {
                    hoja.write_boolean_with_format(fila, columna_xlsx, valor, formato)?
                }
                None => hoja.write_boolean(fila, columna_xlsx, valor)?,
            };
        }
        Columna::Fecha(valor) => {
            let formato = if sombra.is_some() {
                &formatos.grupo_fecha
            } else {
                &formatos.fecha
            };
            hoja.write_number_with_format(fila, columna_xlsx, valor(i)?, formato)?;
        }
    }
    Ok(())
}

fn escribir_numero(
    hoja: &mut Worksheet,
    fila: u32,
    columna_xlsx: u16,
    numero: f64,
    sombra: Option<&Format>,
) -> Result<(), ErrorEscritura> {
    match sombra {
        Some(formato) => hoja.write_number_with_format(fila, columna_xlsx, numero, formato)?,
        None => hoja.write_number(fila, columna_xlsx, numero)?,
    };
    Ok(())
}

fn escribir_hoja(libro: &mut Workbook, datos: &HojaArrow) -> Result<(), ErrorEscritura> {
    let ancho = datos.esquema.fields().len();
    if datos.anchos.len() != ancho {
        return Err(ErrorEscritura::NoAdmitido("anchos de otra longitud".into()));
    }
    for campo in datos.esquema.fields() {
        comprobar_tipo(campo.data_type())?;
    }
    let alto: usize = datos.lotes.iter().map(RecordBatch::num_rows).sum();
    if let Some(sombreado) = &datos.sombreado {
        if sombreado.len() != alto {
            return Err(ErrorEscritura::NoAdmitido(
                "sombreado de otra longitud".into(),
            ));
        }
    }
    let ultima_fila =
        u32::try_from(alto).map_err(|_| ErrorEscritura::NoAdmitido("demasiadas filas".into()))?;
    let ultima_columna = u16::try_from(ancho)
        .map_err(|_| ErrorEscritura::NoAdmitido("demasiadas columnas".into()))?;

    let formatos = Formatos::nuevos();
    let hoja = libro.add_worksheet_with_constant_memory()?;
    hoja.set_name(&datos.nombre)?;
    hoja.set_freeze_panes(1, 0)?;
    if ancho > 0 {
        hoja.autofilter(0, 0, ultima_fila.max(1), ultima_columna - 1)?;
        for (posicion, ancho_columna) in datos.anchos.iter().enumerate() {
            hoja.set_column_width(posicion as u16, *ancho_columna)?;
        }
    }
    for (posicion, campo) in datos.esquema.fields().iter().enumerate() {
        hoja.write_string_with_format(
            0,
            posicion as u16,
            cortar(campo.name()),
            &formatos.cabecera,
        )?;
    }

    let mut fila: u32 = 1;
    let mut indice_fila: usize = 0;
    for lote in &datos.lotes {
        let columnas: Vec<&dyn Array> = lote.columns().iter().map(|c| c.as_ref()).collect();
        let lectores = columnas
            .iter()
            .map(|c| columna(*c))
            .collect::<Result<Vec<_>, _>>()?;
        for i in 0..lote.num_rows() {
            let sombreada = datos
                .sombreado
                .as_ref()
                .is_some_and(|sombreado| sombreado[indice_fila]);
            for (posicion, (datos_columna, lector)) in columnas.iter().zip(&lectores).enumerate() {
                let sombra = if !sombreada {
                    None
                } else if lector.es_fecha() {
                    Some(&formatos.grupo_fecha)
                } else {
                    Some(&formatos.grupo)
                };
                escribir_celda(
                    hoja,
                    (fila, posicion as u16),
                    *datos_columna,
                    lector,
                    i,
                    sombra,
                    &formatos,
                )?;
            }
            fila += 1;
            indice_fila += 1;
        }
    }
    Ok(())
}

fn ruta_parcial(ruta: &Path) -> PathBuf {
    let mut texto: OsString = ruta.as_os_str().to_owned();
    texto.push(".parcial");
    texto.into()
}

/// Escribe el libro en `ruta + ".parcial"` y lo renombra al terminar; ante cualquier error borra
/// el parcial, para que no quede un libro a medias.
pub fn escribir_hojas(ruta: &Path, hojas: &[HojaArrow]) -> Result<(), ErrorEscritura> {
    let parcial = ruta_parcial(ruta);
    let resultado = (|| {
        let mut libro = Workbook::new();
        for hoja in hojas {
            escribir_hoja(&mut libro, hoja)?;
        }
        libro.save(&parcial)?;
        std::fs::rename(&parcial, ruta).map_err(ErrorEscritura::Disco)
    })();
    if resultado.is_err() {
        let _ = std::fs::remove_file(&parcial);
    }
    resultado
}

// ---------------------------------------------------------------------------------------------
// El módulo de Python.

create_exception!(
    cruce_xlsx,
    NoAdmitido,
    PyException,
    "Lo pedido no se puede escribir con este escritor."
);
create_exception!(
    cruce_xlsx,
    TipoNoAdmitido,
    NoAdmitido,
    "Una columna de un tipo que este escritor no escribe."
);
create_exception!(
    cruce_xlsx,
    ValorNoAdmitido,
    NoAdmitido,
    "Un valor que no se puede escribir."
);

impl From<ErrorEscritura> for PyErr {
    fn from(error: ErrorEscritura) -> Self {
        match error {
            ErrorEscritura::TipoNoAdmitido(tipo) => TipoNoAdmitido::new_err(tipo),
            ErrorEscritura::ValorNoAdmitido(motivo) => ValorNoAdmitido::new_err(motivo),
            ErrorEscritura::NoAdmitido(motivo) => NoAdmitido::new_err(motivo),
            ErrorEscritura::Disco(error) => error.into(),
        }
    }
}

fn error_flujo(error: arrow_schema::ArrowError) -> PyErr {
    NoAdmitido::new_err(format!("no se pudo leer el flujo Arrow: {error}"))
}

fn leer_sombreado(objeto: &Bound<'_, PyAny>) -> PyResult<Vec<bool>> {
    let lector = objeto.extract::<PyArrayReader>()?.into_reader()?;
    let tipo = lector.field().data_type().clone();
    if tipo != DataType::Boolean {
        return Err(TipoNoAdmitido::new_err(nombre_tipo(&tipo)));
    }
    let mut sombreado = Vec::new();
    for trozo in lector {
        let trozo = trozo.map_err(error_flujo)?;
        let valores = trozo.as_boolean();
        sombreado.extend((0..valores.len()).map(|i| valores.is_valid(i) && valores.value(i)));
    }
    Ok(sombreado)
}

type HojaDePython<'py> = (
    String,
    Bound<'py, PyAny>,
    Option<Bound<'py, PyAny>>,
    Vec<f64>,
);

/// Escribe un libro `.xlsx` en `ruta`. Cada hoja es `(nombre, datos, sombreado, anchos)`:
/// `datos`, un objeto con `__arrow_c_stream__` (un `pl.DataFrame`); `sombreado`, una serie
/// booleana de su misma longitud o `None`; `anchos`, uno por columna.
#[pyfunction]
fn escribir_libro(py: Python<'_>, ruta: PathBuf, hojas: Vec<HojaDePython<'_>>) -> PyResult<()> {
    let mut preparadas = Vec::with_capacity(hojas.len());
    // Los lotes se leen con el GIL (el flujo lo produce polars); no se copian los datos.
    for (nombre, datos, sombreado, anchos) in hojas {
        let lector = datos.extract::<PyRecordBatchReader>()?.into_reader()?;
        let esquema = lector.schema();
        // Los tipos se miran en el esquema, antes de leer ningún lote: un tipo que no se
        // escribe no tiene por qué importarse.
        for campo in esquema.fields() {
            // polars exporta la columna `Null` con un búfer que arrow-rs rechaza al
            // importarla («doesn't expect buffer at index 0»): no llega a este escritor.
            // Quien llama la convierte antes en texto (todo nulo se escribe igual).
            if campo.data_type() == &DataType::Null {
                return Err(TipoNoAdmitido::new_err("null"));
            }
            comprobar_tipo(campo.data_type())?;
        }
        let lotes = lector.collect::<Result<Vec<_>, _>>().map_err(error_flujo)?;
        let sombreado = sombreado.as_ref().map(leer_sombreado).transpose()?;
        preparadas.push(HojaArrow {
            nombre,
            esquema,
            lotes,
            sombreado,
            anchos,
        });
    }
    // Se escribe sin el GIL: la llamada va en un hilo de las colas de tareas.
    py.detach(|| escribir_hojas(&ruta, &preparadas))?;
    Ok(())
}

#[pymodule]
fn cruce_xlsx(modulo: &Bound<'_, PyModule>) -> PyResult<()> {
    let py = modulo.py();
    modulo.add_function(wrap_pyfunction!(escribir_libro, modulo)?)?;
    modulo.add("NoAdmitido", py.get_type::<NoAdmitido>())?;
    modulo.add("TipoNoAdmitido", py.get_type::<TipoNoAdmitido>())?;
    modulo.add("ValorNoAdmitido", py.get_type::<ValorNoAdmitido>())?;
    Ok(())
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use std::io::Read;

    use arrow_array::{
        ArrayRef, BooleanArray, Date32Array, DurationMicrosecondArray, Float64Array, Int64Array,
        StringArray, TimestampMicrosecondArray, UInt32Array,
    };
    use arrow_schema::Field;

    fn hoja(columnas: Vec<(&str, ArrayRef)>, sombreado: Option<Vec<bool>>) -> HojaArrow {
        let campos: Vec<Field> = columnas
            .iter()
            .map(|(nombre, datos)| Field::new(*nombre, datos.data_type().clone(), true))
            .collect();
        let esquema = Arc::new(Schema::new(campos));
        let anchos = vec![12.0; columnas.len()];
        let lotes = if columnas.is_empty() {
            Vec::new()
        } else {
            let datos = columnas.into_iter().map(|(_, d)| d).collect();
            vec![RecordBatch::try_new(esquema.clone(), datos).unwrap()]
        };
        HojaArrow {
            nombre: "Resultado".into(),
            esquema,
            lotes,
            sombreado,
            anchos,
        }
    }

    fn ruta_temporal(nombre: &str) -> std::path::PathBuf {
        let carpeta = std::env::temp_dir().join(format!("cruce_xlsx_{}", std::process::id()));
        std::fs::create_dir_all(&carpeta).unwrap();
        let ruta = carpeta.join(nombre);
        let _ = std::fs::remove_file(&ruta);
        ruta
    }

    fn parcial(ruta: &Path) -> std::path::PathBuf {
        let mut texto = ruta.as_os_str().to_owned();
        texto.push(".parcial");
        texto.into()
    }

    fn xml_de_la_hoja(ruta: &Path) -> String {
        let archivo = std::fs::File::open(ruta).unwrap();
        let mut zip = zip::ZipArchive::new(archivo).unwrap();
        let mut parte = zip.by_name("xl/worksheets/sheet1.xml").unwrap();
        let mut texto = String::new();
        parte.read_to_string(&mut texto).unwrap();
        texto
    }

    #[test]
    fn escribe_cabecera_y_tipos() {
        let ruta = ruta_temporal("tipos.xlsx");
        let datos = hoja(
            vec![
                (
                    "texto",
                    Arc::new(StringArray::from(vec![Some("=1+1"), None, Some("")])) as _,
                ),
                (
                    "entero",
                    Arc::new(Int64Array::from(vec![Some(-3), Some(7), None])) as _,
                ),
                ("sin_signo", Arc::new(UInt32Array::from(vec![1, 2, 3])) as _),
                (
                    "decimal",
                    Arc::new(Float64Array::from(vec![Some(1.5), None, Some(-0.25)])) as _,
                ),
                (
                    "booleano",
                    Arc::new(BooleanArray::from(vec![Some(true), Some(false), None])) as _,
                ),
                // 2026-09-01 son 20 697 días desde 1970-01-01.
                (
                    "fecha",
                    Arc::new(Date32Array::from(vec![Some(20_697), None, Some(0)])) as _,
                ),
                (
                    "momento",
                    Arc::new(TimestampMicrosecondArray::from(vec![
                        Some(20_697 * 86_400_000_000 + 43_200_000_000),
                        None,
                        Some(0),
                    ])) as _,
                ),
            ],
            Some(vec![false, true, false]),
        );
        escribir_hojas(&ruta, &[datos]).unwrap();
        assert!(ruta.exists());
        assert!(!parcial(&ruta).exists());
        let xml = xml_de_la_hoja(&ruta);
        // El texto que parece fórmula queda como texto.
        assert!(xml.contains("=1+1"));
        assert!(!xml.contains("<f>"));
        assert!(xml.contains(r#"<autoFilter ref="A1:G4"/>"#));
        assert!(xml.contains(r#"ySplit="1""#));
        // 2026-09-01 en Excel es 46 266; con las 12:00, 46 266,5; 1970-01-01, 25 569.
        assert!(xml.contains("<v>46266</v>"));
        assert!(xml.contains("<v>46266.5</v>"));
        assert!(xml.contains("<v>25569</v>"));
        assert!(xml.contains(r#"t="b""#));
    }

    #[test]
    fn corta_textos_largos() {
        let ruta = ruta_temporal("largo.xlsx");
        // «ñ» ocupa dos bytes: el corte va por caracteres, no por bytes.
        let largo: String = "ñ".repeat(40_000);
        let datos = hoja(
            vec![("texto", Arc::new(StringArray::from(vec![largo])) as _)],
            None,
        );
        escribir_hojas(&ruta, &[datos]).unwrap();
        let xml = xml_de_la_hoja(&ruta);
        assert_eq!(xml.matches('ñ').count(), 32_767);
    }

    #[test]
    fn rechaza_tipo_desconocido() {
        let ruta = ruta_temporal("duracion.xlsx");
        let datos = hoja(
            vec![(
                "duracion",
                Arc::new(DurationMicrosecondArray::from(vec![1_i64])) as _,
            )],
            None,
        );
        match escribir_hojas(&ruta, &[datos]) {
            Err(ErrorEscritura::TipoNoAdmitido(tipo)) => assert_eq!(tipo, "duration[µs]"),
            otro => panic!("se esperaba TipoNoAdmitido: {otro:?}"),
        }
        assert!(!ruta.exists());
        assert!(!parcial(&ruta).exists());
    }

    #[test]
    fn rechaza_decimal_no_finito() {
        let ruta = ruta_temporal("nan.xlsx");
        let datos = hoja(
            vec![(
                "decimal",
                Arc::new(Float64Array::from(vec![1.0, f64::NAN])) as _,
            )],
            None,
        );
        match escribir_hojas(&ruta, &[datos]) {
            Err(ErrorEscritura::ValorNoAdmitido(motivo)) => assert_eq!(motivo, "decimal no finito"),
            otro => panic!("se esperaba ValorNoAdmitido: {otro:?}"),
        }
        assert!(!ruta.exists());
        assert!(!parcial(&ruta).exists());
    }

    #[test]
    fn hoja_sin_columnas() {
        let ruta = ruta_temporal("vacia.xlsx");
        escribir_hojas(&ruta, &[hoja(Vec::new(), None)]).unwrap();
        let xml = xml_de_la_hoja(&ruta);
        assert!(!xml.contains("autoFilter"));
        assert!(!xml.contains("<cols>"));
    }

    #[test]
    fn rechaza_timestamp_con_zona() {
        let ruta = ruta_temporal("zona.xlsx");
        let momento = TimestampMicrosecondArray::from(vec![0_i64]).with_timezone("UTC");
        let datos = hoja(vec![("momento", Arc::new(momento) as _)], None);
        match escribir_hojas(&ruta, &[datos]) {
            Err(ErrorEscritura::TipoNoAdmitido(tipo)) => assert_eq!(tipo, "datetime[µs, UTC]"),
            otro => panic!("se esperaba TipoNoAdmitido: {otro:?}"),
        }
        assert!(!ruta.exists());
    }

    #[test]
    fn sombreado_de_otra_longitud() {
        let ruta = ruta_temporal("sombra.xlsx");
        let datos = hoja(
            vec![("entero", Arc::new(Int64Array::from(vec![1, 2])) as _)],
            Some(vec![true]),
        );
        assert!(matches!(
            escribir_hojas(&ruta, &[datos]),
            Err(ErrorEscritura::NoAdmitido(_))
        ));
        assert!(!ruta.exists());
    }
}
