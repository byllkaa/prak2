@echo off
setlocal
set "CONFIG=%~1"
if not defined CONFIG set "CONFIG=config.xml"
set "OPERATION=%~2"
if not defined OPERATION set "OPERATION=all"
pushd "%~dp0"
py -3 -m src --config "%CONFIG%" --operation "%OPERATION%"
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
