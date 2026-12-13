@echo off
chcp 1251 >nul
title Yandex Browser Debug Mode
echo ===================================================
echo   Запуск Яндекс Браузера для работы с ИИ
echo ===================================================
echo.
echo [1/2] Закрываем старые фоновые процессы...
taskkill /F /IM browser.exe >nul 2>&1
timeout /t 1 /nobreak >nul

echo [2/2] Запускаем браузер с портом 9222...
start "" "C:\Program Files\Yandex\YandexBrowser\Application\browser.exe" --remote-debugging-port=9222 --user-data-dir="%LOCALAPPDATA%\Yandex\YandexBrowser\User Data AI"

echo.
echo ===================================================
echo   Браузер успешно запущен! Порт 9222 активен.
echo ===================================================
echo.
timeout /t 3 /nobreak >nul