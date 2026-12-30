@echo off
rem Double-click to open the dashboard on this computer. Close this window to stop it.
rem Needs Python 3.10 or later; nothing else has to be installed.
setlocal
set "PY="
if defined EAQS_PYTHON set "PY=%EAQS_PYTHON%"
if not defined PY set "PY=py"
"%PY%" -B -X utf8 "%~dp0board.py" %*
if errorlevel 1 pause
