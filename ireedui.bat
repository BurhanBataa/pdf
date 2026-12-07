@echo off
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8

powershell -NoProfile -Command "[DateTimeOffset]::Now.ToUnixTimeSeconds()" > "%TEMP%\pdf_start.txt"
set /p START=<"%TEMP%\pdf_start.txt"

python ireedui.py --interactive
set RESULT=%ERRORLEVEL%

powershell -NoProfile -Command "$elapsed = [DateTimeOffset]::Now.ToUnixTimeSeconds() - %START%; if (%RESULT% -eq 0) { New-BurntToastNotification -Text 'PDF Text Replace', ('Process finished in ' + $elapsed + ' seconds.') } else { New-BurntToastNotification -Text 'PDF Text Replace', 'Process failed.' }"

del "%TEMP%\pdf_start.txt"
exit