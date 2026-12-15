# Compila las dos ruedas del escritor .xlsx en Rust (backend\rust\cruce_xlsx) y deja
# en "ruedas" las de Windows (x64) y Linux ARM (Raspberry Pi), con su SHA256SUMS.
#
# Uso:  .\construir_rust.ps1           compila las dos
#
# Hace falta, en esta PC: Rust (cargo) con los destinos x86_64-pc-windows-msvc y
# aarch64-unknown-linux-gnu (rustup target add ...), y maturin y ziglang en
# backend\.venv (pip install -r backend\requirements-dev.txt). La rueda de Linux se
# compila cruzada con zig, para que sirva en cualquier Linux ARM con glibc 2.28 o más.
# En la Raspberry no se compila nada: instalar.sh instala estas ruedas.
#
# "ruedas" va en el .zip (empaquetar.ps1) pero no en git: son binarios que se generan.
#
# Este archivo se guarda en UTF-8 con BOM: sin él, Windows PowerShell 5.1 lo
# lee como ANSI y los acentos de los mensajes salen rotos.

param(
    # La raíz del proyecto; por defecto, una carpeta por encima de scripts\.
    [string]$Raiz = ""
)
# Aquí y no en el valor por defecto: en PowerShell 5.1, $PSScriptRoot puede estar vacío
# mientras se leen los parámetros.
if (-not $Raiz) { $Raiz = Split-Path $PSScriptRoot -Parent }

# 'Continue': maturin y cargo escriben su avance por stderr, y con 'Stop' PowerShell 5.1
# lo toma por un error. Cada orden se comprueba con $LASTEXITCODE.
$ErrorActionPreference = 'Continue'

function Terminar([string]$mensaje) {
    Write-Host ''
    Write-Host "  [ERROR] $mensaje"
    Write-Host ''
    exit 1
}

$carpetaRust = Join-Path $Raiz 'backend\rust\cruce_xlsx'
$python = Join-Path $Raiz 'backend\.venv\Scripts\python.exe'
$carpetaRuedas = Join-Path $Raiz 'ruedas'

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    Terminar 'No se encontró cargo (Rust). Instálelo desde https://rustup.rs y vuelva a intentarlo.'
}
if (-not (Test-Path -LiteralPath (Join-Path $carpetaRust 'Cargo.toml'))) {
    Terminar "No se encontró el proyecto de Rust en $carpetaRust."
}
if (-not (Test-Path -LiteralPath $python)) {
    Terminar 'No se encontró backend\.venv. Ejecute iniciar.bat y después pip install -r requirements-dev.txt.'
}
$instalados = @(& rustup target list --installed)
foreach ($destino in @('x86_64-pc-windows-msvc', 'aarch64-unknown-linux-gnu')) {
    if ($instalados -notcontains $destino) {
        Terminar "Falta el destino de Rust $destino. Instálelo con: rustup target add $destino"
    }
}
& $python -m maturin --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    Terminar 'No se encontró maturin en backend\.venv. Instálelo con: pip install -r requirements-dev.txt (en backend).'
}

# maturin busca zig en el PATH (o con un «python3» que en Windows suele ser el acceso
# directo de la Tienda): se le da el que trae el paquete ziglang del entorno.
$carpetaZig = (& $python -c "import ziglang, os; print(os.path.dirname(ziglang.__file__))")
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $carpetaZig 'zig.exe'))) {
    Terminar 'No se encontró ziglang en backend\.venv. Instálelo con: pip install -r requirements-dev.txt (en backend).'
}
$env:PATH = "$carpetaZig;$env:PATH"

New-Item -ItemType Directory -Force -Path $carpetaRuedas | Out-Null
Get-ChildItem -LiteralPath $carpetaRuedas -Filter 'cruce_xlsx-*.whl' | Remove-Item -Force
Remove-Item -LiteralPath (Join-Path $carpetaRuedas 'SHA256SUMS') -Force -ErrorAction SilentlyContinue

$manifiesto = Join-Path $carpetaRust 'Cargo.toml'

Write-Host ''
Write-Host '  Compilando la rueda de Windows...'
& $python -m maturin build --release --target x86_64-pc-windows-msvc --interpreter $python --manifest-path $manifiesto -o $carpetaRuedas
if ($LASTEXITCODE -ne 0) { Terminar 'No se pudo compilar la rueda de Windows.' }

Write-Host ''
Write-Host '  Compilando la rueda de Linux ARM (con zig)...'
& $python -m maturin build --release --target aarch64-unknown-linux-gnu --zig --compatibility manylinux_2_28 --interpreter $python --manifest-path $manifiesto -o $carpetaRuedas
if ($LASTEXITCODE -ne 0) { Terminar 'No se pudo compilar la rueda de Linux ARM.' }

$ruedas = @(Get-ChildItem -LiteralPath $carpetaRuedas -Filter 'cruce_xlsx-*.whl' | Sort-Object Name)
if ($ruedas.Count -ne 2) { Terminar "Se esperaban 2 ruedas y hay $($ruedas.Count)." }

$lineas = foreach ($rueda in $ruedas) {
    $huella = (Get-FileHash -LiteralPath $rueda.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$huella  $($rueda.Name)`n"
}
[IO.File]::WriteAllText((Join-Path $carpetaRuedas 'SHA256SUMS'), (-join $lineas), (New-Object Text.UTF8Encoding($false)))

Write-Host ''
Write-Host '  Listo:'
foreach ($rueda in $ruedas) { Write-Host "    $($rueda.Name)" }
Write-Host ''
