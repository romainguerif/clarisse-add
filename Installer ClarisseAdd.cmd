@echo off
rem Installation de ClarisseAdd en un double-clic : shelf, demarrage,
rem LuxCore (pyluxcore, cache des noyaux GPU) et modules C++.
rem Clarisse doit etre ferme : l'installeur refuse sinon.
setlocal
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not exist "%PY%" (
  echo Aucun Python 3.10+ trouve dans %LOCALAPPDATA%\Programs\Python.
  pause
  exit /b 1
)
"%PY%" install.py
echo.
if errorlevel 1 (echo Installation terminee avec des avertissements, voir ci-dessus.) else (echo Installation terminee.)
pause
