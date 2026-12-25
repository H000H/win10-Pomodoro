@echo off
setlocal
rem ============================================================
rem  Pomodoro Timer launcher
rem  If Python (with Tkinter) is installed elsewhere, edit PYW below.
rem  -B disables .pyc / __pycache__ writing; pythonw avoids a console.
rem ============================================================
set "PYW=D:\python311\pythonw.exe"
set "APP=%~dp0pomodoro_timer.pyw"

if not exist "%PYW%" (
    for %%I in (pythonw.exe) do set "PYW=%%~$PATH:I"
)

if not exist "%PYW%" (
    echo pythonw.exe was not found. Please edit start_timer.bat and set PYW.
    pause
    exit /b 1
)

start "" "%PYW%" -B "%APP%"
endlocal
