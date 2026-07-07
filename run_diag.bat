@echo off
py "%~dp0diag_app.py" %*
if errorlevel 1 pause
