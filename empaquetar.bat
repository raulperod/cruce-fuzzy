@echo off
chcp 65001 >nul
title CRUCE_FUZZY - Empaquetar

REM  Guarda el proyecto en un .zip sin dependencias (.venv, node_modules) ni
REM  caches. La logica y la lista de lo que queda fuera estan en empaquetar.ps1.
REM  Uso:  empaquetar.bat              deja el .zip en la carpeta "respaldos"
REM        empaquetar.bat D:\copias    lo deja en la carpeta indicada

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0empaquetar.ps1" %*
set RESULTADO=%errorlevel%
pause
exit /b %RESULTADO%
