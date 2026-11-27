@echo off
setlocal
cd /d "%~dp0"

if exist ".env" (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if not "%%~A"=="" set "%%~A=%%~B"
  )
)

if "%~1"=="" (
  ".venv\Scripts\releaseminion.exe" drift v0.1.20 dev --repo ..\openminion-dev
  echo.
  pause
) else (
  ".venv\Scripts\releaseminion.exe" %*
)
