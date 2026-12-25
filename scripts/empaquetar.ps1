# Guarda el proyecto en un .zip sin dependencias ni archivos generados.
#
# Uso:  empaquetar.bat                 deja el .zip en la carpeta "respaldos"
#       empaquetar.bat D:\copias       lo deja en la carpeta indicada
#
# Qué queda fuera y por qué:
#   - Dependencias: backend\.venv y frontend\node_modules. Se reinstalan con
#     iniciar.bat (o sin conexión, desde requirements-bloqueado.txt).
#   - Cachés de herramientas (__pycache__, .pytest_cache, .mypy_cache,
#     .ruff_cache, *.tsbuildinfo): se regeneran solas.
#   - Restos de regenerar el bloqueado (backend\.tmp, cierre.txt), la carpeta
#     "paquetes" de la instalación sin conexión y .env con la configuración local.
#   - Archivos de datos (.csv, .xlsx, .xls, .parquet) fuera de "ejemplos": la
#     misma regla que en .gitignore. Los de "ejemplos" son ficticios y sí van.
#   - backend\datos: la base de usuarios (contraseñas con hash, entradas vigentes).
#     Una copia no debe llevarse las cuentas de una instalación a otra. Por si
#     CRUCE_DIRECTORIO_DATOS la puso en otro sitio del proyecto, tampoco va
#     ningún *.sqlite3 (ni sus -wal y -shm), esté donde esté.
#   - Ningún *.token: el del túnel de Cloudflare vive sólo en la Raspberry
#     (/etc/cruce_fuzzy/tunel.token) y no debe viajar en una copia.
#   - Los .zip anteriores, para que una copia no contenga a las de antes.
#   - saves: las configuraciones guardadas de quien usa la aplicación. Llevan
#     nombres de columna de sus archivos, y en la Raspberry se copiarían al
#     código instalado; cada cual guarda las suyas en su equipo.
#   - copias: las copias de la base de la Raspberry que baja bajar-copia-base.ps1
#     (hashes de contraseñas y registro de actividad) y su registro.
#   - backend\rust\...\target: lo que deja compilar el escritor .xlsx en Rust. Lo que
#     sí va son las ruedas ya compiladas, en "ruedas" (véase abajo).
#   - Las herramientas de diseño, que no son parte de la aplicación:
#     install_skills (sus instaladores, casi 50 MB) y .impeccable (su estado de
#     trabajo y los informes de crítica), y .superpowers (el registro de avance de
#     los planes mientras se implementan).
#
# ruedas SÍ va (y no está en git): las dos ruedas del escritor .xlsx en Rust, la de
# Windows y la de Linux ARM, con su SHA256SUMS. Antes de empaquetar, si falta alguna o
# el código de backend\rust\cruce_xlsx es más nuevo que la más vieja, se llama a
# construir_rust.ps1; si falla, no se hace el .zip (la Raspberry no compila nada).
#
# Dentro del .zip, y sólo ahí, se escribe backend\version-instalada.txt con la fecha y el
# código del último cambio de git: es lo que «Estado del servidor» enseña como versión.
#
# frontend\dist SÍ va: es la interfaz ya construida, y es lo que permite
# arrancar en una máquina sin npm (véase «Instalación sin conexión» en el README).
# Va al final del .zip, con su index.html el último: al descomprimir con
# «python3 -m zipfile -e» (en la Raspberry) cada archivo toma la hora en que se
# extrae, y si frontend\src saliera después, iniciar.sh creería que la interfaz
# construida es más vieja que su código (avisaría, o con npm la reconstruiría).
#
# Este archivo se guarda en UTF-8 con BOM: sin él, Windows PowerShell 5.1 lo
# lee como ANSI y los acentos de los mensajes salen rotos.

param(
    [string]$Destino
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

# La raíz del proyecto, una carpeta por encima de scripts\.
$raiz = Split-Path $PSScriptRoot -Parent
# Fijo, no el nombre de la carpeta: el README (y quien instala en la Raspberry) espera
# CRUCE_FUZZY_<fecha>_<hora>.zip con la carpeta CRUCE_FUZZY dentro, y el clon del
# repositorio puede llamarse de otra forma (cruce-fuzzy, el de GitHub).
$nombreProyecto = 'CRUCE_FUZZY'
$carpetaRustProyecto = Join-Path $raiz 'backend\rust'

$carpetasExcluidas = @(
    '.venv', 'node_modules', '__pycache__', '.pytest_cache', '.mypy_cache',
    '.ruff_cache', '.tmp', 'paquetes', 'respaldos', '.git',
    'install_skills', '.impeccable', '.superpowers', 'saves', 'copias'
)
# La base de usuarios no viaja en las copias (véase la cabecera).
$carpetaDatosUsuarios = Join-Path $raiz 'backend\datos'
$archivosExcluidos = @('.env', 'cierre.txt')
$extensionesExcluidas = @(
    '.pyc', '.pyo', '.tsbuildinfo', '.zip', '.sqlite3', '.sqlite3-wal', '.sqlite3-shm', '.token'
)
$extensionesDatos = @('.csv', '.xlsx', '.xls', '.parquet')

if ($Destino) {
    # Relativa a la carpeta desde la que se lanza, como cualquier otra orden.
    $carpetaSalida = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destino).TrimEnd('\')
} else {
    $carpetaSalida = Join-Path $raiz 'respaldos'
}
New-Item -ItemType Directory -Force -Path $carpetaSalida | Out-Null

$marca = Get-Date -Format 'yyyy-MM-dd_HHmm'
$rutaZip = Join-Path $carpetaSalida "${nombreProyecto}_$marca.zip"
if (Test-Path $rutaZip) {
    # Dos copias en el mismo minuto: se distinguen por los segundos.
    $marca = Get-Date -Format 'yyyy-MM-dd_HHmmss'
    $rutaZip = Join-Path $carpetaSalida "${nombreProyecto}_$marca.zip"
}

function Get-RutaRelativa([string]$ruta) {
    return $ruta.Substring($raiz.Length).TrimStart('\')
}

# Se recorre a mano en vez de con Get-ChildItem -Recurse para no entrar
# nunca en node_modules o .venv: son decenas de miles de archivos.
function Get-ArchivosIncluidos([string]$carpeta) {
    foreach ($subcarpeta in [IO.Directory]::EnumerateDirectories($carpeta)) {
        $nombre = [IO.Path]::GetFileName($subcarpeta)
        if ($carpetasExcluidas -contains $nombre) { continue }
        # Lo que deja compilar Rust, sólo bajo backend\rust (otra «target» sí iría).
        if ($nombre -eq 'target' -and
            $subcarpeta.StartsWith($carpetaRustProyecto + '\', [StringComparison]::OrdinalIgnoreCase)) { continue }
        # Si la copia se guarda dentro del proyecto, tampoco se incluye a sí misma.
        if ($subcarpeta -eq $carpetaSalida) { continue }
        if ($subcarpeta -eq $carpetaDatosUsuarios) { continue }
        Get-ArchivosIncluidos $subcarpeta
    }
    foreach ($archivo in [IO.Directory]::EnumerateFiles($carpeta)) {
        $nombre = [IO.Path]::GetFileName($archivo)
        $extension = [IO.Path]::GetExtension($archivo).ToLowerInvariant()
        if ($archivosExcluidos -contains $nombre) { continue }
        if ($extensionesExcluidas -contains $extension) { continue }
        if ($extensionesDatos -contains $extension) {
            $relativa = Get-RutaRelativa $archivo
            if (-not $relativa.StartsWith('ejemplos\', [StringComparison]::OrdinalIgnoreCase)) {
                continue
            }
        }
        $archivo
    }
}

# Las ruedas de Rust: las que faltan o las que quedaron viejas se vuelven a compilar.
function Test-RuedasAlDia {
    $carpetaRuedas = Join-Path $raiz 'ruedas'
    $windows = @(Get-ChildItem -LiteralPath $carpetaRuedas -Filter 'cruce_xlsx-*-win_amd64.whl' -ErrorAction SilentlyContinue)
    $linux = @(Get-ChildItem -LiteralPath $carpetaRuedas -Filter 'cruce_xlsx-*-manylinux_2_28_aarch64.whl' -ErrorAction SilentlyContinue)
    if (-not $windows -or -not $linux) { return $false }
    if (-not (Test-Path -LiteralPath (Join-Path $carpetaRuedas 'SHA256SUMS'))) { return $false }
    $masVieja = @($windows + $linux | ForEach-Object { $_.LastWriteTimeUtc } | Sort-Object)[0]
    $carpetaCrate = Join-Path $carpetaRustProyecto 'cruce_xlsx'
    if (-not (Test-Path -LiteralPath $carpetaCrate)) { return $true }
    $prefijoTarget = (Join-Path $carpetaCrate 'target') + '\'
    $masNuevo = Get-ChildItem -LiteralPath $carpetaCrate -Recurse -File |
        Where-Object { -not $_.FullName.StartsWith($prefijoTarget, [StringComparison]::OrdinalIgnoreCase) } |
        Where-Object { $_.LastWriteTimeUtc -gt $masVieja } |
        Select-Object -First 1
    return -not $masNuevo
}

if (-not (Test-RuedasAlDia)) {
    Write-Host ''
    Write-Host '  Las ruedas de Rust faltan o están viejas; se compilan (construir_rust.ps1)...'
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'construir_rust.ps1') -Raiz $raiz
    if ($LASTEXITCODE -ne 0) {
        Write-Host ''
        Write-Host '  [ERROR] No se pudieron compilar las ruedas de Rust; no se crea el .zip.'
        Write-Host ''
        exit 1
    }
    if (-not (Test-RuedasAlDia)) {
        Write-Host ''
        Write-Host '  [ERROR] Tras compilar, las ruedas de Rust siguen faltando o viejas; no se crea el .zip.'
        Write-Host ''
        exit 1
    }
}

# La versión que se empaqueta. Sin git (una copia descomprimida) va la que ya trajera.
$version = ''
$archivoVersion = Join-Path $raiz 'backend\version-instalada.txt'
if ((Test-Path -LiteralPath (Join-Path $raiz '.git')) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    $version = "$(& git -C $raiz log -1 --format='%cs %h')".Trim()
    if ($version -and (& git -C $raiz status --porcelain --untracked-files=no)) {
        $version += ' con cambios'
    }
}

Write-Host ''
Write-Host "  Empaquetando $nombreProyecto..."

$archivos = @(Get-ArchivosIncluidos $raiz)
if ($version) { $archivos = @($archivos | Where-Object { $_ -ne $archivoVersion }) }

# frontend\dist al final y su index.html el último (véase la cabecera).
$prefijoDist = (Join-Path $raiz 'frontend\dist') + '\'
$indiceDist = $prefijoDist + 'index.html'
$enDist = { param($ruta) $ruta.StartsWith($prefijoDist, [StringComparison]::OrdinalIgnoreCase) }
$archivos = @(
    @($archivos | Where-Object { -not (& $enDist $_) })
    @($archivos | Where-Object { (& $enDist $_) -and $_ -ne $indiceDist })
    @($archivos | Where-Object { $_ -eq $indiceDist })
)

# Se escribe primero con otro nombre: si algo falla a medias, no queda un
# .zip incompleto que parezca una copia buena.
$rutaTemporal = "$rutaZip.parcial"
$flujo = $null
$zip = $null
try {
    $flujo = [IO.File]::Open($rutaTemporal, [IO.FileMode]::CreateNew)
    $zip = New-Object IO.Compression.ZipArchive($flujo, [IO.Compression.ZipArchiveMode]::Create)
    if ($version) {
        $escritor = New-Object IO.StreamWriter(
            $zip.CreateEntry("$nombreProyecto/backend/version-instalada.txt").Open())
        $escritor.Write("$version`n")
        $escritor.Dispose()
    }
    foreach ($archivo in $archivos) {
        # Dentro del .zip todo cuelga de una carpeta con el nombre del
        # proyecto, y con barras normales, que es lo que marca el formato.
        $entrada = "$nombreProyecto/" + ((Get-RutaRelativa $archivo) -replace '\\', '/')
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $zip, $archivo, $entrada, [IO.Compression.CompressionLevel]::Optimal
        ) | Out-Null
    }
    $zip.Dispose(); $zip = $null
    $flujo.Dispose(); $flujo = $null
    Move-Item -LiteralPath $rutaTemporal -Destination $rutaZip
} catch {
    if ($zip) { $zip.Dispose() }
    if ($flujo) { $flujo.Dispose() }
    if (Test-Path -LiteralPath $rutaTemporal) { Remove-Item -LiteralPath $rutaTemporal -Force }
    Write-Host ''
    Write-Host '  [ERROR] No se pudo crear el archivo .zip.'
    Write-Host "          $($_.Exception.Message)"
    Write-Host '          Si un archivo está abierto en otro programa, ciérrelo y vuelva a intentarlo.'
    exit 1
}

$megas = (Get-Item -LiteralPath $rutaZip).Length / 1MB
$sinDist = -not (Test-Path (Join-Path $raiz 'frontend\dist\index.html'))

Write-Host ''
Write-Host ("  Listo: {0} archivos, {1:N1} MB" -f $archivos.Count, $megas)
Write-Host "  $rutaZip"
if ($sinDist) {
    Write-Host ''
    Write-Host '  Aviso: la interfaz no está construida (falta frontend\dist). La copia'
    Write-Host '  sirve igual, pero para arrancarla hará falta npm en la otra máquina.'
}
Write-Host ''
