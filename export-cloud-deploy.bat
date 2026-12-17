@echo off
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "%~dp0export-cloud-deploy.ps1" -Replace
exit /b %errorlevel%
