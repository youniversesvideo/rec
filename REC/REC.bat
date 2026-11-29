@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0rec.pyw" & exit /b)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0rec.pyw" & exit /b)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" (
  start "" "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" "%~dp0rec.pyw"
  exit /b
)
echo No encuentro Python. Ejecuta primero instalar.bat
pause
