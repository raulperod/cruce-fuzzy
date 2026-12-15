# Baja a esta PC la copia diaria más reciente de la base de usuarios de la Raspberry.
#
# Las copias diarias viven en el mismo disco que la base: si falla, se pierden las dos.
# Este script la saca de la Raspberry por SSH (README, «Sacar las copias de la base a
# otra PC»), comprueba que es una base SQLite sana y conserva las últimas -Conservar.
# Pensado para una tarea programada de Windows: no pregunta nada, y lo que pasa lo
# escribe en bajar-copia.log, en la misma carpeta de las copias.
#
# Necesita, en la Raspberry, /usr/local/sbin/cruce-copia-reciente y su regla de sudo, y
# en esta PC, la clave SSH con la que ya se entra a la Raspberry sin contraseña.
#
# La copia sólo viaja con un intercambio de claves poscuántico (mlkem768x25519 o
# sntrup761x25519; auditoría criptográfica de 12-2026: lo que viaja hoy podría
# descifrarse mañana). El ssh que trae Windows (9.5) no tiene ninguno: hace falta
# Win32-OpenSSH 10 o posterior (winget install Microsoft.OpenSSH.Preview) y decirle al
# script dónde está con -Ssh. Con otro ssh, no se conecta y lo dice en el registro.
#
# Las copias llevan los hashes de las contraseñas y el registro de actividad: la carpeta
# debe estar en un disco cifrado (BitLocker) y fuera de carpetas que se sincronizan con
# la nube.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bajar-copia-base.ps1 `
#       -Equipo usuario@IP-DE-LA-PI -Carpeta "D:\Copias CRUCE" `
#       -Ssh "C:\Program Files\OpenSSH\ssh.exe"

param(
    [Parameter(Mandatory = $true)][string]$Equipo,
    [Parameter(Mandatory = $true)][string]$Carpeta,
    [ValidateRange(1, 3650)][int]$Conservar = 30,
    # El Python con el que se comprueba la copia; por defecto, el del proyecto.
    [string]$Python = "",
    # El ssh con el que conectarse; por defecto, el primero del PATH.
    [string]$Ssh = "ssh"
)

# Aquí y no en el valor por defecto: en PowerShell 5.1, $PSScriptRoot está vacío
# mientras se leen los parámetros.
if (-not $Python) { $Python = Join-Path (Split-Path $PSScriptRoot -Parent) "backend\.venv\Scripts\python.exe" }

$ErrorActionPreference = "Stop"
$patronNombre = '^usuarios-\d{8}-\d{4}(\d{2})?(-\d+)?\.sqlite3$'
# Los intercambios de claves poscuánticos que se aceptan, en orden de preferencia.
$kexPoscuanticos = @("mlkem768x25519-sha256", "sntrup761x25519-sha512", "sntrup761x25519-sha512@openssh.com")

New-Item -ItemType Directory -Force -Path $Carpeta | Out-Null
$registro = Join-Path $Carpeta "bajar-copia.log"

function Apuntar([string]$texto) {
    $linea = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $texto
    Add-Content -Path $registro -Value $linea -Encoding UTF8
    # Write-Host y no Write-Output: lo que se escribe no debe mezclarse con lo que
    # devuelve la función que llama.
    Write-Host $linea
}

$parcial = Join-Path $Carpeta (".parcial-{0}.sqlite3" -f $PID)
$errores = Join-Path $Carpeta (".parcial-{0}.txt" -f $PID)

function Bajar {
    # Devuelve 0 si la copia quedó guardada (o ya estaba) y 1 si no.
    # Sólo los poscuánticos que conoce este ssh: uno que no conoce haría fallar a ssh.
    $conocidos = @(& $Ssh -Q kex 2>$null)
    $kex = @($kexPoscuanticos | Where-Object { $conocidos -contains $_ })
    if ($kex.Count -eq 0) {
        Apuntar ("FALLA: el ssh «{0}» no tiene intercambio de claves poscuántico y la copia no viaja sin él. Instale Win32-OpenSSH 10 o posterior (winget install Microsoft.OpenSSH.Preview) y páselo con -Ssh `"C:\Program Files\OpenSSH\ssh.exe`"." -f $Ssh)
        return 1
    }
    # Con cmd y no con PowerShell: PowerShell 5.1 trata como texto lo que sale de un
    # programa y estropearía los bytes de la base. BatchMode: sin preguntar nada.
    # La ruta del ssh puede llevar espacios («Program Files»): va entre comillas, y cmd
    # se lanza con ProcessStartInfo porque PowerShell 5.1 estropea las comillas de un
    # argumento con espacios; /s quita sólo las comillas de fuera.
    $orden = '"{0}" -o BatchMode=yes -o ConnectTimeout=30 -o KexAlgorithms={1} {2} sudo -n /usr/local/sbin/cruce-copia-reciente > "{3}" 2> "{4}"' -f $Ssh, ($kex -join ","), $Equipo, $parcial, $errores
    $inicio = New-Object System.Diagnostics.ProcessStartInfo
    $inicio.FileName = Join-Path $env:SystemRoot "System32\cmd.exe"
    $inicio.Arguments = '/d /s /c "{0}"' -f $orden
    $inicio.UseShellExecute = $false
    $proceso = [System.Diagnostics.Process]::Start($inicio)
    $proceso.WaitForExit()
    $codigo = $proceso.ExitCode
    $dicho = ""
    if (Test-Path $errores) { $dicho = (Get-Content -Path $errores -Raw -Encoding UTF8) }
    if ($null -eq $dicho) { $dicho = "" }
    $dicho = $dicho.Trim()
    if ($codigo -ne 0) {
        Apuntar ("FALLA: la Raspberry no entregó la copia (código {0}). {1}" -f $codigo, $dicho)
        return 1
    }

    # El nombre de la copia lo dice la Raspberry por la salida de errores; si no es el
    # esperado, se usa la fecha de hoy (nunca un nombre que venga de fuera tal cual).
    $nombre = ($dicho -split "`r?`n")[-1].Trim()
    if ($nombre -notmatch $patronNombre) {
        $nombre = "usuarios-{0}.sqlite3" -f (Get-Date -Format "yyyyMMdd-HHmm")
    }

    $bytes = [System.IO.File]::ReadAllBytes($parcial)
    $cabecera = [System.Text.Encoding]::ASCII.GetString($bytes, 0, [Math]::Min(16, $bytes.Length))
    if ($bytes.Length -lt 512 -or $cabecera -ne "SQLite format 3`0") {
        Apuntar ("FALLA: lo recibido no es una base SQLite ({0} bytes)." -f $bytes.Length)
        return 1
    }
    if (Test-Path $Python) {
        $prueba = "import sqlite3,sys,pathlib; c=sqlite3.connect(pathlib.Path(sys.argv[1]).resolve().as_uri()+'?immutable=1',uri=True); r=c.execute('pragma integrity_check').fetchone()[0]; print(r); sys.exit(0 if r=='ok' else 1)"
        $resultado = & $Python -I -c $prueba $parcial 2>&1
        if ($LASTEXITCODE -ne 0) {
            Apuntar ("FALLA: la copia no pasa la comprobación de SQLite: {0}" -f ($resultado -join " "))
            return 1
        }
    }
    else {
        Apuntar "Aviso: no se encontró el Python del proyecto; sólo se miró la cabecera de la copia."
    }

    $final = Join-Path $Carpeta $nombre
    if (Test-Path $final) {
        Apuntar ("Sin cambios: {0} ya estaba en la carpeta." -f $nombre)
    }
    else {
        Move-Item -Path $parcial -Destination $final
        Apuntar ("Copia guardada: {0} ({1:N0} KB)." -f $nombre, ($bytes.Length / 1KB))
    }

    # Se conservan las -Conservar más recientes; el nombre lleva la fecha, así que el
    # orden alfabético es el del tiempo. Sólo se tocan los archivos con ese nombre.
    $copias = @(Get-ChildItem -Path $Carpeta -File | Where-Object { $_.Name -match $patronNombre } | Sort-Object Name)
    if ($copias.Count -gt $Conservar) {
        $sobran = $copias[0..($copias.Count - $Conservar - 1)]
        foreach ($vieja in $sobran) { Remove-Item -Path $vieja.FullName }
        Apuntar ("Se borraron {0} copias antiguas; quedan {1}." -f $sobran.Count, $Conservar)
    }
    return 0
}

$salida = 1
try {
    $salida = Bajar
}
catch {
    Apuntar ("FALLA: {0}" -f $_.Exception.Message)
}
finally {
    Remove-Item -Path $parcial, $errores -ErrorAction SilentlyContinue
}
exit $salida
