@echo off
echo Instalando lo necesario (puede tardar unos minutos)...
python -m pip install --upgrade pip
python -m pip install -r "%~dp0requirements.txt"
echo.
echo Listo! Ahora abre "Iniciar grabadora.bat"
pause
