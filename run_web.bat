@echo off
py "%~dp0diag_web.py" %*
if errorlevel 1 pause
