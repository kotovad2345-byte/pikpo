@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv-build\Scripts\python.exe (echo Сначала запустите СОБРАТЬ_EXE.bat & pause & exit /b 1)
.venv-build\Scripts\python.exe run.py 2> run_log.txt
if errorlevel 1 (type run_log.txt & pause)
