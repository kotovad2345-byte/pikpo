@echo off
chcp 65001 >nul
cd /d "%~dp0"
set LOG=%~dp0build_log.txt
echo === Сборка программы Кучность === > "%LOG%"
echo === Сборка программы Кучность ===
set PY=
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY if exist "%ProgramFiles%\Python313\python.exe" set PY="%ProgramFiles%\Python313\python.exe"
if not defined PY where py >nul 2>nul && set PY=py -3.13
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (echo Python не найден. Установите Python 3.13 с python.org. & echo PYTHON NOT FOUND>> "%LOG%" & pause & exit /b 1)
echo Используется: %PY%
echo PY=%PY%>> "%LOG%"
%PY% --version >> "%LOG%" 2>&1
if not exist .venv-build %PY% -m venv .venv-build >> "%LOG%" 2>&1
if not exist .venv-build\Scripts\python.exe (echo Не удалось создать окружение, см. build_log.txt & echo VENV FAILED>> "%LOG%" & pause & exit /b 1)
set VPY=.venv-build\Scripts\python.exe
echo [1/2] Установка пакетов, несколько минут...
%VPY% -m pip install --upgrade pip >> "%LOG%" 2>&1
%VPY% -m pip install -r requirements.txt pyinstaller pywin32 pytest >> "%LOG%" 2>&1
if errorlevel 1 (echo Ошибка установки пакетов, см. build_log.txt & echo STEP1 FAILED>> "%LOG%" & pause & exit /b 1)
echo STEP1 OK>> "%LOG%"
echo [2/2] Сборка exe...
%VPY% build.py >> "%LOG%" 2>&1
if errorlevel 1 (echo Ошибка сборки, см. build_log.txt & echo STEP2 FAILED>> "%LOG%" & pause & exit /b 1)
echo BUILD OK>> "%LOG%"
echo.
echo ГОТОВО: dist\Kuchnost\Kuchnost.exe
start "" explorer dist\Kuchnost
timeout /t 5 >nul
