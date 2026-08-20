@echo off
title MCP 1c-base (server)
rem Zapusk MCP-servera raboty s bazoy 1C. Derzhat okno otkrytym.
rem Dlya postoyannoy raboty - obernut v sluzhbu (nssm), sm. instrukciyu.
:loop
C:\Python312-32\python.exe C:\1c-mcp\mcp_base_server.py
echo.
echo Server ostanovilsya. Perezapusk cherez 5 sekund (Ctrl+C - vyhod).
timeout /t 5 >nul
goto loop
