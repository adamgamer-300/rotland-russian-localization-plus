@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
  py -3 install.py %*
) else (
  python install.py %*
)
if errorlevel 1 echo Установка не завершена. Проверьте сообщение выше и наличие Python 3.10+.
pause
