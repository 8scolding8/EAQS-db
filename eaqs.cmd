@echo off
rem EAQS-db launcher for Windows: eaqs.cmd <command>
rem Python is chosen in this order: EAQS_PYTHON, the package .venv,
rem the interpreter recorded by "setup" (runtime\python.txt, used only if that file still exists),
rem "py -3.13", "python". A copied folder may carry a record from another machine; it is skipped then.
setlocal
set "EAQS_HOME=%~dp0"
set "EAQS_PY="
set "EAQS_PYARGS="
if defined EAQS_PYTHON set "EAQS_PY=%EAQS_PYTHON%"
if not defined EAQS_PY if exist "%EAQS_HOME%.venv\Scripts\python.exe" set "EAQS_PY=%EAQS_HOME%.venv\Scripts\python.exe"
if not defined EAQS_PY if exist "%EAQS_HOME%runtime\python.txt" set /p EAQS_PY=<"%EAQS_HOME%runtime\python.txt"
if defined EAQS_PY if not defined EAQS_PYTHON if not exist "%EAQS_PY%" set "EAQS_PY="
if not defined EAQS_PY (
  where py >nul 2>nul && set "EAQS_PY=py" && set "EAQS_PYARGS=-3.13"
)
if not defined EAQS_PY set "EAQS_PY=python"
"%EAQS_PY%" %EAQS_PYARGS% -I -B -X utf8 "%EAQS_HOME%eaqs.py" %*
exit /b %ERRORLEVEL%
