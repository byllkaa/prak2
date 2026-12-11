@echo off
set CONFIG=%1
if "%CONFIG%"=="" set CONFIG=config.xml
set OPERATION=%2
if "%OPERATION%"=="" set OPERATION=all
python -m src --config "%CONFIG%" --operation "%OPERATION%"
