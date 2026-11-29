@echo off
chcp 65001 >nul
title Instalar REC
cd /d "%~dp0"
echo.
echo   REC - instalacion
echo.

call :findpy
if not defined PY (
  echo  [1/3] Instalando Python...
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  call :findpy
)
if not defined PY (
  echo.
  echo  No se pudo instalar Python. Instalalo desde https://www.python.org
  echo  marcando "Add python.exe to PATH" y vuelve a ejecutar este archivo.
  pause
  exit /b 1
)
echo  [1/3] Python OK

echo  [2/3] Instalando el modulo de sonido (pyaudiowpatch)...
%PY% -m pip install --disable-pip-version-check --upgrade pyaudiowpatch

echo  [3/3] Comprobando ffmpeg...
where ffmpeg >nul 2>nul && goto ffok
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe" goto ffok
if exist "%~dp0ffmpeg.exe" goto ffok
winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
:ffok
echo  ffmpeg OK

rem --- acceso directo "REC" en el escritorio y en el menu Inicio ---
for /f "delims=" %%i in ('%PY% -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"') do set "PYW=%%i"
if defined PYW (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$w=New-Object -ComObject WScript.Shell; foreach($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))){ $old=Join-Path $d 'Grabador de Pantalla.lnk'; if(Test-Path $old){Remove-Item $old}; $s=$w.CreateShortcut((Join-Path $d 'REC.lnk')); $s.TargetPath='%PYW%'; $s.Arguments='\"%~dp0rec.pyw\"'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0rec.ico'; $s.Description='REC - grabador de pantalla'; $s.Save() }" >nul 2>nul
  echo  Acceso directo "REC" creado en el escritorio y en el menu Inicio.
)

echo.
echo  Listo. Abre REC desde el escritorio o con REC.bat
echo.
pause
exit /b 0

:findpy
set "PY="
py -3 --version >nul 2>nul && (set "PY=py -3" & goto :eof)
python --version >nul 2>nul && (set "PY=python" & goto :eof)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
goto :eof
