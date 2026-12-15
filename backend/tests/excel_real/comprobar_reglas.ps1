<#
.SYNOPSIS
    Comprueba con Excel de verdad las reglas de validación de un libro.

.DESCRIPTION
    Abre el libro en sólo lectura (sin actualizar vínculos, sin avisos), y para cada caso
    del archivo JSON: escribe el valor en memoria, lee Range.Validation.Value (si el valor
    cumple la validación de la celda), lee el color con que Excel pinta la celda
    (DisplayFormat.Interior.Color; con trama, también DisplayFormat.Interior.Pattern y
    PatternColor) e intenta quitar la protección con la contraseña.
    Nunca guarda el libro. Sale con 0 sólo si todo cuadra; si no, una línea por falla.

    Cada caso: {"hoja": "...", "celda": "B2", "escribir": "texto"|null,
                "espera_valida": true|false|null, "espera_color": "#RRGGBB"|null,
                "espera_trama": número de XlPattern|null, "espera_color_trama": "#RRGGBB"|null,
                "contrasena": "texto"|null}
    (null en un campo = no se comprueba / no se escribe).
    Un error de Excel en un caso se apunta como falla de ese caso y se sigue con los
    demás; la etiqueta de cada falla dice si la hoja estaba protegida.

    Límite conocido: Excel avisa de una reparación del archivo con un cuadro de diálogo que
    DisplayAlerts=$false suprime. Si el libro se abre y la hoja responde, se da por abierto;
    no se puede distinguir una apertura "limpia" de una reparada en silencio. Comprobado con
    un libro de control roto a propósito (un atributo repetido en una validación): Excel no
    lo abre en sólo lectura y el script sale con 1 ("No se pudo completar…"), así que al
    menos un XML mal formado sí se detecta.

.PARAMETER Libro
    Ruta del .xlsx.
.PARAMETER Casos
    Ruta del .json con la lista de casos (UTF-8). Un caso puede llevar además "nota"
    (texto libre que sólo se muestra con -Detalle).
.PARAMETER Detalle
    Escribe una línea por caso con lo que Excel respondió, cuadre o no.
#>
param(
    [Parameter(Mandatory = $true)][string]$Libro,
    [Parameter(Mandatory = $true)][string]$Casos,
    [switch]$Detalle
)

$ErrorActionPreference = 'Stop'
$fallos = New-Object System.Collections.Generic.List[string]

function ConvertTo-ColorHex([int]$bgr) {
    $r = $bgr -band 0xFF
    $g = ($bgr -shr 8) -band 0xFF
    $b = ($bgr -shr 16) -band 0xFF
    return ('#{0:X2}{1:X2}{2:X2}' -f $r, $g, $b)
}

function Liberar($objeto) {
    if ($null -ne $objeto) {
        try { [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($objeto) } catch { }
    }
}

if (-not (Test-Path -LiteralPath $Libro)) { Write-Host "No existe el libro: $Libro"; exit 2 }
if (-not (Test-Path -LiteralPath $Casos)) { Write-Host "No existe el archivo de casos: $Casos"; exit 2 }
$rutaLibro = (Resolve-Path -LiteralPath $Libro).Path
$lista = @(Get-Content -LiteralPath $Casos -Raw -Encoding UTF8 | ConvertFrom-Json | ForEach-Object { $_ })

$excel = $null
$libroAbierto = $null
try {
    $excel = New-Object -ComObject Excel.Application
    $excel.Visible = $false
    $excel.DisplayAlerts = $false
    $libroAbierto = $excel.Workbooks.Open($rutaLibro, 0, $true)
    if ($null -eq $libroAbierto) { throw 'Excel no abrió el libro.' }

    $n = 0
    foreach ($caso in $lista) {
        $n++
        $etiqueta = "Caso $n ($($caso.hoja)!$($caso.celda))"
        $hoja = $null; $celda = $null
        $antes = $fallos.Count
        $valida = $null; $color = $null; $trama = $null; $colorTrama = $null
        try {
            try { $hoja = $libroAbierto.Worksheets.Item([string]$caso.hoja) }
            catch { $fallos.Add("$etiqueta`: la hoja no existe."); continue }
            # Con la protección en la etiqueta, una falla dice si la hoja estaba protegida.
            $estado = if ($hoja.ProtectContents) { 'protegida' } else { 'sin proteger' }
            $etiqueta = "Caso $n ($($caso.hoja)!$($caso.celda), hoja $estado)"
            $hoja.Activate()
            $celda = $hoja.Range([string]$caso.celda)

            if ($null -ne $caso.contrasena) {
                try { $hoja.Unprotect([string]$caso.contrasena) } catch { }
                if ($hoja.ProtectContents) {
                    $fallos.Add("$etiqueta`: la contraseña no desprotege la hoja.")
                }
            }

            if ($null -ne $caso.escribir) {
                $celda.Value2 = [string]$caso.escribir
            }

            if ($null -ne $caso.espera_valida) {
                try { $valida = [bool]$celda.Validation.Value }
                catch { $fallos.Add("$etiqueta`: la celda no tiene validación."); $valida = $null }
                if ($null -ne $valida -and $valida -ne [bool]$caso.espera_valida) {
                    $fallos.Add("$etiqueta`: con '$($caso.escribir)' Excel da valida=$valida y se esperaba $($caso.espera_valida).")
                }
            }

            if ($null -ne $caso.espera_color) {
                $color = ConvertTo-ColorHex ([int]$celda.DisplayFormat.Interior.Color)
                if ($color -ne ([string]$caso.espera_color).ToUpper()) {
                    $fallos.Add("$etiqueta`: el color es $color y se esperaba $($caso.espera_color).")
                }
            }

            if ($null -ne $caso.espera_trama) {
                $trama = [int]$celda.DisplayFormat.Interior.Pattern
                if ($trama -ne [int]$caso.espera_trama) {
                    $fallos.Add("$etiqueta`: la trama es $trama y se esperaba $($caso.espera_trama).")
                }
            }

            if ($null -ne $caso.espera_color_trama) {
                $colorTrama = ConvertTo-ColorHex ([int]$celda.DisplayFormat.Interior.PatternColor)
                if ($colorTrama -ne ([string]$caso.espera_color_trama).ToUpper()) {
                    $fallos.Add("$etiqueta`: el color de la trama es $colorTrama y se esperaba $($caso.espera_color_trama).")
                }
            }
        }
        catch {
            # Un error de Excel en un caso (escribir en una celda bloqueada, por ejemplo)
            # se cuenta como falla de ese caso y se sigue con los demás.
            $fallos.Add("$etiqueta`: Excel dio un error: $($_.Exception.Message)")
        }
        finally {
            if ($Detalle) {
                $resultado = if ($fallos.Count -gt $antes) { 'FALLO' } else { 'ok' }
                Write-Host ("{0} | {1} | escrito='{2}' valida={3} (esperada {4}) color={5} (esperado {6}) trama={7} (esperada {8}) color de trama={9} (esperado {10}) | {11}" -f `
                        $resultado, $etiqueta, $caso.escribir, $valida, $caso.espera_valida, $color, $caso.espera_color, $trama, $caso.espera_trama, $colorTrama, $caso.espera_color_trama, $caso.nota)
            }
            Liberar $celda
            Liberar $hoja
        }
    }
}
catch {
    $fallos.Add("No se pudo completar la comprobación con Excel: $($_.Exception.Message)")
}
finally {
    if ($null -ne $libroAbierto) {
        try { $libroAbierto.Close($false) } catch { }
        Liberar $libroAbierto
    }
    if ($null -ne $excel) {
        try { $excel.Quit() } catch { }
        Liberar $excel
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}

if ($fallos.Count -gt 0) {
    foreach ($f in $fallos) { Write-Host $f }
    exit 1
}
Write-Host "Todos los casos cuadran ($($lista.Count))."
exit 0
