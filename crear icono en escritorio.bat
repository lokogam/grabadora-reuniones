@echo off
rem Busca pythonw.exe: primero la instalacion normal de Python 3.12 y si no, el que este en el PATH.
set PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe
if not exist "%PYW%" for /f "delims=" %%i in ('where pythonw 2^>nul') do if not defined PYW_PATH set PYW_PATH=%%i
if not exist "%PYW%" set PYW=%PYW_PATH%
if not exist "%PYW%" (
    echo No se encontro pythonw.exe. Instala Python desde https://www.python.org/downloads/
    echo marcando la opcion "Add python.exe to PATH" y vuelve a ejecutar este archivo.
    pause
    exit /b 1
)
set SCRIPT=%~dp0grabadora.py
set CARP=%~dp0
powershell -NoProfile -ExecutionPolicy Bypass -Command "$q=[char]34; $ws=New-Object -ComObject WScript.Shell; $s=$ws.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Grabadora de reuniones.lnk'); $s.TargetPath=$env:PYW; $s.Arguments=$q+$env:SCRIPT+$q; $s.WorkingDirectory=$env:CARP; $s.IconLocation=$env:SystemRoot+'\System32\SndVol.exe,0'; $s.Save()"
echo.
echo Listo! Ya tienes el icono "Grabadora de reuniones" en tu Escritorio.
echo No muevas esta carpeta de lugar, o vuelve a ejecutar este archivo.
pause
