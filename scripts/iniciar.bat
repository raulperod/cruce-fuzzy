@echo off
chcp 65001 >nul
setlocal
title CRUCE_FUZZY
REM  La raiz del proyecto, una carpeta por encima de scripts\.
cd /d "%~dp0.."

REM  Puerto: el que se indique como argumento, o si no se indica ninguno, uno
REM  al azar y libre (distinto en cada ejecucion, no siempre el mismo 8000).
REM  Se sortea un numero y se comprueba que nadie lo este usando ya; si esta
REM  ocupado se prueba con otro. Pedirle a Windows directamente "un puerto
REM  libre" (puerto 0) no sirve para esto: suele devolver el mismo que se
REM  acaba de soltar si nada mas lo tomo en medio, y eso no es al azar.
REM  Si tras varios intentos no se pudiera, se cae al 8000 de siempre.
set PUERTO=%1
if "%PUERTO%"=="" for /f %%P in ('powershell -NoProfile -Command "$r=0;for($i=0;$i -lt 20;$i++){$r=Get-Random -Minimum 20000 -Maximum 65000;try{$l=[System.Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,$r);$l.Start();$l.Stop();break}catch{}};$r"') do set PUERTO=%%P
if "%PUERTO%"=="" set PUERTO=8000
set PY=backend\.venv\Scripts\python.exe

echo.
echo   CRUCE_FUZZY
echo   ==================================================
echo.

REM --------------------------------------------------------------------------
REM  1. Python
REM --------------------------------------------------------------------------
where python >nul 2>nul
if errorlevel 1 (
    echo   [ERROR] No se encontro Python en el PATH.
    echo           Instale Python 3.11 o superior desde python.org y marque
    echo           la casilla "Add Python to PATH" durante la instalacion.
    echo.
    pause
    exit /b 1
)

REM --------------------------------------------------------------------------
REM  2. Entorno virtual
REM --------------------------------------------------------------------------
if not exist "%PY%" (
    echo   Primera ejecucion: preparando el entorno de Python.
    echo   Esto tarda un par de minutos y solo ocurre una vez.
    echo.
    python -m venv backend\.venv
    if errorlevel 1 goto :fallo_venv
    "%PY%" -m pip install --upgrade pip --quiet
    set INSTALAR=1
)

REM --------------------------------------------------------------------------
REM  3. Dependencias
REM
REM  No basta con que exista el entorno: si el proyecto gano una dependencia
REM  desde la ultima vez, aqui faltaria. Se comprueba importando lo que hace
REM  falta, que cuesta medio segundo, en vez de suponer que ya esta.
REM --------------------------------------------------------------------------
if not defined INSTALAR (
    "%PY%" -c "import fastapi, uvicorn, polars, fastexcel, xlsxwriter, openpyxl, rapidfuzz, numpy, pydantic_settings" >nul 2>nul
    if errorlevel 1 (
        echo   Faltan dependencias nuevas del proyecto. Instalando...
        set INSTALAR=1
    )
)
if defined INSTALAR (
    echo   Instalando dependencias...
    "%PY%" -m pip install -r backend\requirements-bloqueado.txt --quiet
    if errorlevel 1 goto :fallo_dependencias
    "%PY%" -c "import openpyxl" >nul 2>nul
    if errorlevel 1 goto :fallo_dependencias
    echo   Entorno de Python listo.
    echo.
)

REM --------------------------------------------------------------------------
REM  3b. Escritor .xlsx rapido (Rust)
REM
REM  Su rueda va en ruedas\ del .zip. Se instala sin internet (--no-index
REM  --no-deps) si no carga o si las ruedas cambiaron desde la ultima vez:
REM  backend\.venv\ruedas-instaladas.txt es la copia de ruedas\SHA256SUMS con
REM  que se instalo. Sin ella la aplicacion funciona igual: las descargas .xlsx
REM  se escriben con xlsxwriter, mas despacio. Por eso nunca se detiene aqui.
REM --------------------------------------------------------------------------
set RUEDA=
for %%W in (ruedas\cruce_xlsx-*-win_amd64.whl) do set "RUEDA=%%W"
if not defined RUEDA goto :sin_rueda
fc /b ruedas\SHA256SUMS backend\.venv\ruedas-instaladas.txt >nul 2>nul
if errorlevel 1 goto :instalar_rueda
"%PY%" -c "import cruce_xlsx" >nul 2>nul
if errorlevel 1 goto :instalar_rueda
goto :rueda_lista
:instalar_rueda
echo   Instalando el escritor .xlsx rapido...
del /q backend\.venv\ruedas-instaladas.txt >nul 2>nul
"%PY%" -m pip install --disable-pip-version-check --no-index --no-deps --force-reinstall --quiet "%RUEDA%"
if errorlevel 1 goto :fallo_rueda
if exist ruedas\SHA256SUMS copy /y ruedas\SHA256SUMS backend\.venv\ruedas-instaladas.txt >nul
echo   Escritor .xlsx rapido listo.
echo.
goto :rueda_lista
:fallo_rueda
echo   [AVISO] No se pudo instalar el escritor .xlsx rapido, mensaje de arriba.
echo           La aplicacion funciona igual: las descargas .xlsx tardan mas.
echo.
goto :rueda_lista
:sin_rueda
echo   [AVISO] No esta la rueda del escritor .xlsx rapido en ruedas\.
echo           La aplicacion funciona igual: las descargas .xlsx tardan mas.
echo.
:rueda_lista

REM --------------------------------------------------------------------------
REM  4. Interfaz web
REM
REM  Se reconstruye tambien cuando el codigo fuente es mas reciente que lo
REM  construido: si no, quien ya la habia construido se quedaria con una
REM  version antigua sin enterarse.
REM --------------------------------------------------------------------------
set CONSTRUIR=
if not exist "frontend\dist\index.html" set CONSTRUIR=1
if not defined CONSTRUIR (
    REM  Sin tuberias ni continuaciones de linea: con ^^ y ^| el escapado se rompe
    REM  y la falla pasa desapercibida, que es peor que no comprobar nada.
    powershell -NoProfile -Command "$d=(Get-Item 'frontend\dist\index.html').LastWriteTime; $m=[datetime]::MinValue; foreach($x in Get-ChildItem 'frontend\src','frontend\package.json','frontend\index.html','frontend\vite.config.ts' -Recurse -File -ErrorAction SilentlyContinue){ if($x.LastWriteTime -gt $m){$m=$x.LastWriteTime} }; if($m -gt $d){ exit 1 }; exit 0"
    if errorlevel 1 (
        echo   La interfaz cambio desde la ultima vez: hay que reconstruirla.
        set CONSTRUIR=1
    )
)
if defined CONSTRUIR (
    where npm >nul 2>nul
    if errorlevel 1 goto :falta_node
    echo   Construyendo la interfaz web...
    echo.
    pushd frontend
    call npm install --no-fund --no-audit
    if errorlevel 1 ( popd & goto :fallo_npm )
    call npm run build
    if errorlevel 1 ( popd & goto :fallo_npm )
    popd
    echo   Interfaz construida.
    echo.
)

REM --------------------------------------------------------------------------
REM  5. Archivos de ejemplo para poder probar sin buscar datos
REM
REM  Se comprueba el ultimo que se anadio, no el primero: asi tambien se
REM  generan los que falten a quien ya tenia los antiguos.
REM --------------------------------------------------------------------------
if not exist "ejemplos\padron_sucio.xlsx" (
    "%PY%" ejemplos\crear_ejemplos.py
    echo.
)

REM --------------------------------------------------------------------------
REM  6. Abrir el navegador en cuanto el servidor responda
REM
REM  En una sola linea y sin tuberia: dentro de comillas el ^| no se escapa,
REM  PowerShell recibia el ^ como argumento, la peticion fallaba siempre y el
REM  navegador nunca se abria. Con $null= se descarta la respuesta sin tuberia.
REM --------------------------------------------------------------------------
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 120;$i++){try{$null=Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:%PUERTO%/api/salud' -TimeoutSec 1; Start-Process 'http://127.0.0.1:%PUERTO%'; break}catch{Start-Sleep -Milliseconds 500}}"

REM --------------------------------------------------------------------------
REM  7. Servidor
REM --------------------------------------------------------------------------
echo   Iniciando el servidor en http://127.0.0.1:%PUERTO%
echo.
echo   El navegador se abrira solo en unos segundos. Podra elegir entre
echo   cruzar dos archivos, consolidar un archivo base, separar un archivo,
echo   encontrar duplicados, comparar dos versiones, unir varios archivos,
echo   limpiar columnas o revisar un archivo.
echo   Archivos de ejemplo para todas las funciones en: ejemplos\
echo.
echo   Para detener el servicio: presione Ctrl+C o cierre esta ventana.
echo   ==================================================
echo.

cd backend
.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port %PUERTO%
set CODIGO=%errorlevel%
cd ..

if not "%CODIGO%"=="0" (
    echo.
    echo   El servidor termino con un error.
    echo   Si el mensaje habla del puerto, puede que ya este en uso:
    echo   ejecute este archivo indicando otro, por ejemplo:  iniciar.bat 8080
    echo.
    pause
)
exit /b %CODIGO%

REM --------------------------------------------------------------------------
REM  Errores de preparacion
REM --------------------------------------------------------------------------
:fallo_venv
echo.
echo   [ERROR] No se pudo crear el entorno virtual de Python.
echo           Compruebe que tiene permisos de escritura en esta carpeta.
echo.
pause
exit /b 1

:fallo_dependencias
echo.
echo   [ERROR] No se pudieron instalar las dependencias de Python.
echo           Sin conexion a internet, consulte el apartado
echo           "Instalacion sin conexion a internet" del README.
echo.
pause
exit /b 1

:falta_node
echo.
echo   [ERROR] La interfaz web no esta construida y no se encontro npm.
echo           Instale Node.js 18 o superior, o copie una carpeta
echo           frontend\dist ya construida desde otro equipo.
echo.
pause
exit /b 1

:fallo_npm
echo.
echo   [ERROR] Fallo la construccion de la interfaz web.
echo           Revise los mensajes anteriores.
echo.
pause
exit /b 1
