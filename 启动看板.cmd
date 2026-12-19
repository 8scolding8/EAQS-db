@echo off
rem EAQS-db dashboard: double-click to start the local, read-only dashboard service and open it in the browser.
rem Close this window to stop it.
call "%~dp0eaqs.cmd" serve --open
pause
