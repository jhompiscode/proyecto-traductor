@echo off
cd /d "%~dp0"
set "CODEX_PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"

where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 backend\app.py
  goto :end
)

where python >nul 2>nul
if %ERRORLEVEL%==0 (
  python backend\app.py
  goto :end
)

if exist "%CODEX_PY%" (
  "%CODEX_PY%" backend\app.py
  goto :end
)

echo No se encontro Python. Instala Python 3 o ejecuta el proyecto desde un entorno que lo incluya.
pause

:end
