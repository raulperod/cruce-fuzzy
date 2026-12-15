# Pasa al repositorio público (raulperod/cruce-fuzzy) la versión del último commit de este,
# el privado.
#
# El público no comparte historial con el privado: se creó con un solo commit para que no
# salieran las IPs, las cuentas y los riesgos aceptados que había en los primeros. Por eso
# no se hace «git push» al público: se saca el último commit con «git archive», que deja
# fuera docs/privado/ (export-ignore en .gitattributes), y se pone encima del público como
# un commit más.
#
# Antes de subir nada comprueba que no sale nada privado:
#   - que no haya nada de docs/privado/;
#   - que ningún archivo contenga lo de docs/privado/vigilar-publico.txt (una expresión
#     regular por línea; la lista vive allí porque es justo lo que no debe publicarse, y
#     por eso tampoco se escribe aquí);
#   - gitleaks, si está instalado (winget install Gitleaks.Gitleaks).
# Si algo falla, no sube nada y dice el archivo y la línea, nunca el texto encontrado.
#
# Sin -Subir sólo enseña lo que cambiaría. Necesita el árbol de trabajo limpio: lo que no
# tenga commit no iría al público.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File actualizar-publico.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File actualizar-publico.ps1 -Subir

param(
    [string]$Remoto = "https://github.com/raulperod/cruce-fuzzy.git",
    [string]$Mensaje = "",
    [switch]$Subir
)

$ErrorActionPreference = "Stop"
# Los acentos de los mensajes, también con la salida redirigida a un archivo o a otro programa.
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$raiz = $PSScriptRoot
$listaPrivada = Join-Path $raiz "docs\privado\vigilar-publico.txt"
# Binarios: no se buscan textos dentro (los .xlsx van comprimidos).
$extensionesBinarias = @(".xlsx", ".xls", ".png", ".ico", ".zip", ".whl", ".parquet")

function Invoke-Git {
    # git escribe su progreso en la salida de errores; en PowerShell 5.1, con «Stop», eso
    # cuenta como error aunque git termine bien. Se mira su código de salida. Sin bloque
    # param: con él, PowerShell tomaría «-C», «-q» o «-m» por parámetros de la función.
    $Argumentos = $args
    $anterior = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $salida = & git @Argumentos 2>$null
    } finally {
        $ErrorActionPreference = $anterior
    }
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo ejecutar «git $($Argumentos[0])» (código $LASTEXITCODE)."
    }
    return $salida
}

function Test-NadaPrivado {
    param([string]$Carpeta)
    $problemas = @()
    if (Test-Path (Join-Path $Carpeta "docs\privado")) {
        $problemas += "La copia lleva docs\privado: revise export-ignore en .gitattributes."
    }
    $patrones = @(Get-Content -LiteralPath $listaPrivada -Encoding UTF8 |
        Where-Object { $_.Trim() -and -not $_.TrimStart().StartsWith("#") })
    $archivos = Get-ChildItem -LiteralPath $Carpeta -Recurse -File -Force |
        Where-Object {
            $_.FullName -notlike "*\.git\*" -and
            $extensionesBinarias -notcontains $_.Extension.ToLower()
        }
    for ($i = 0; $i -lt $patrones.Count; $i++) {
        $encontrados = $archivos | Select-String -Pattern $patrones[$i] -Encoding UTF8
        foreach ($e in $encontrados) {
            $relativa = $e.Path.Substring($Carpeta.Length + 1)
            # El número de la expresión de la lista, nunca el texto: es lo privado.
            $problemas += "$relativa, línea $($e.LineNumber): coincide con la expresión $($i + 1) de vigilar-publico.txt."
        }
    }
    $gitleaks = Get-Command gitleaks -ErrorAction SilentlyContinue
    if ($gitleaks) {
        $anterior = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $null = & $gitleaks.Source dir --redact --no-banner --log-level error $Carpeta 2>&1
        } finally {
            $ErrorActionPreference = $anterior
        }
        if ($LASTEXITCODE -ne 0) {
            $problemas += "gitleaks encontró algo que parece un secreto. Ejecute «gitleaks dir --redact» sobre el proyecto para ver dónde."
        }
    } else {
        Write-Host "Aviso: gitleaks no está instalado; no se buscaron secretos con él."
    }
    return $problemas
}

$trabajo = Join-Path ([System.IO.Path]::GetTempPath()) ("cruce-publico-" + [guid]::NewGuid().ToString("N"))
try {
    if (-not (Test-Path -LiteralPath $listaPrivada)) {
        throw "Falta $listaPrivada, la lista de lo que no debe salir. Sin ella no se publica."
    }
    $pendiente = Invoke-Git -C $raiz status --porcelain
    if ($pendiente) {
        throw "Hay cambios sin commit en el proyecto. Haga el commit (o descártelos) y repita: sólo se publica lo que tiene commit."
    }
    $version = (Invoke-Git -C $raiz rev-parse --short HEAD) | Select-Object -First 1

    New-Item -ItemType Directory -Path $trabajo | Out-Null
    $copia = Join-Path $trabajo "publico"
    Write-Host "Bajando el repositorio público..."
    Invoke-Git clone -q --depth 1 $Remoto $copia | Out-Null

    # Todo fuera menos .git, y encima la versión del privado: así lo que se borró en el
    # privado también desaparece del público.
    Get-ChildItem -LiteralPath $copia -Force |
        Where-Object { $_.Name -ne ".git" } |
        Remove-Item -Recurse -Force
    $paquete = Join-Path $trabajo "publico.tar"
    Invoke-Git -C $raiz archive --format=tar -o $paquete HEAD | Out-Null
    & (Join-Path $env:SystemRoot "System32\tar.exe") -xf $paquete -C $copia
    if ($LASTEXITCODE -ne 0) { throw "No se pudo extraer la copia (tar, código $LASTEXITCODE)." }

    $problemas = @(Test-NadaPrivado -Carpeta $copia)
    if ($problemas.Count -gt 0) {
        Write-Host "No se publica nada:"
        $problemas | ForEach-Object { Write-Host "  - $_" }
        exit 1
    }

    Invoke-Git -C $copia add -A | Out-Null
    $cambios = @(Invoke-Git -C $copia status --porcelain)
    if ($cambios.Count -eq 0 -or -not $cambios[0]) {
        Write-Host "El repositorio público ya tiene la versión $version. No hay nada que subir."
        exit 0
    }
    Write-Host "Cambios respecto al público ($($cambios.Count) archivos):"
    $cambios | Select-Object -First 40 | ForEach-Object { Write-Host "  $_" }
    if ($cambios.Count -gt 40) { Write-Host "  ... y $($cambios.Count - 40) más." }

    if (-not $Subir) {
        Write-Host "No se subió nada. Para publicarlo, repita con -Subir."
        exit 0
    }
    if (-not $Mensaje) { $Mensaje = "Actualización desde la versión $version del privado" }
    Invoke-Git -C $copia commit -q -m $Mensaje | Out-Null
    Invoke-Git -C $copia push -q origin HEAD:main | Out-Null
    Write-Host "Publicada la versión $version en $Remoto."
    exit 0
} catch {
    Write-Host "ERROR: $($_.Exception.Message)"
    exit 1
} finally {
    if (Test-Path -LiteralPath $trabajo) {
        Remove-Item -LiteralPath $trabajo -Recurse -Force -ErrorAction SilentlyContinue
    }
}
