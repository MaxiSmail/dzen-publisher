# ========================================================
# Настройка Yandex Browser MCP для Antigravity на новом ПК
# ========================================================
$ErrorActionPreference = "Continue"

Write-Host "====================================================" -ForegroundColor Cyan
Write-Host "   Настройка Yandex Browser MCP для Antigravity" -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Определение путей (относительно скрипта)
$SCRIPT_DIR = Split-Path -Parent $MyInvocation.MyCommand.Path
$BUILD_JS = Join-Path $SCRIPT_DIR "build\index.js"
$GEMINI_DIR = "$env:USERPROFILE\.gemini"
$MCP_CONFIG_PATH = "$GEMINI_DIR\config\mcp_config.json"
$MCP_TOOLS_DIR = "$GEMINI_DIR\antigravity\mcp\yandex-browser"
$MCP_TOOLS_DIR_IDE = "$GEMINI_DIR\antigravity-ide\mcp\yandex-browser"

# 2. Проверка Node.js
Write-Host "[1/5] Проверка Node.js..." -ForegroundColor Yellow
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (!$nodeCmd) {
    if (Test-Path "C:\Program Files\nodejs\node.exe") {
        $env:PATH = "C:\Program Files\nodejs;$env:PATH"
        $nodeCmd = "C:\Program Files\nodejs\node.exe"
    } else {
        Write-Host "Node.js не найден. Устанавливаем Node.js LTS через winget..." -ForegroundColor Yellow
        winget install OpenJS.NodeJS.LTS -e --accept-package-agreements --accept-source-agreements --silent
        $env:PATH = "C:\Program Files\nodejs;$env:PATH"
    }
}
Write-Host "✓ Node.js готов." -ForegroundColor Green

# 3. Сборка проекта (если нужно)
Write-Host "[2/5] Проверка зависимостей и сборки..." -ForegroundColor Yellow
if (!(Test-Path (Join-Path $SCRIPT_DIR "node_modules"))) {
    Set-Location $SCRIPT_DIR
    & "C:\Program Files\nodejs\npm.cmd" install
}
if (!(Test-Path $BUILD_JS)) {
    Set-Location $SCRIPT_DIR
    & "C:\Program Files\nodejs\node.exe" "$SCRIPT_DIR\node_modules\typescript\bin\tsc"
}
Write-Host "✓ Сборка сервера готова." -ForegroundColor Green

# 4. Регистрация в mcp_config.json
Write-Host "[3/5] Регистрация MCP-сервера в Antigravity..." -ForegroundColor Yellow
if (!(Test-Path "$GEMINI_DIR\config")) {
    New-Item -ItemType Directory -Path "$GEMINI_DIR\config" -Force | Out-Null
}

$buildJsNorm = $BUILD_JS -replace '\\', '/'
$jsonContent = @{}
if (Test-Path $MCP_CONFIG_PATH) {
    try {
        $jsonContent = Get-Content $MCP_CONFIG_PATH -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {}
}
if (!$jsonContent.mcpServers) {
    $jsonContent = [PSCustomObject]@{ mcpServers = [PSCustomObject]@{} }
}

$jsonContent.mcpServers | Add-Member -Name "yandex-browser" -MemberType NoteProperty -Value ([PSCustomObject]@{
    command = "node"
    args = @($buildJsNorm)
    env = [PSCustomObject]@{
        YANDEX_BROWSER_PATH = "C:/Program Files/Yandex/YandexBrowser/Application/browser.exe"
    }
}) -Force

$jsonContent | ConvertTo-Json -Depth 10 | Set-Content $MCP_CONFIG_PATH -Encoding UTF8
Write-Host "✓ mcp_config.json обновлен." -ForegroundColor Green

# 5. Экспорт схем инструментов
Write-Host "[4/5] Экспорт схем инструментов..." -ForegroundColor Yellow
foreach ($dir in @($MCP_TOOLS_DIR, $MCP_TOOLS_DIR_IDE)) {
    if (!(Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
}
$sourceSchemas = Join-Path $SCRIPT_DIR "schemas"
if (Test-Path $sourceSchemas) {
    Copy-Item "$sourceSchemas\*" -Destination $MCP_TOOLS_DIR -Force
    Copy-Item "$sourceSchemas\*" -Destination $MCP_TOOLS_DIR_IDE -Force
}
Write-Host "✓ Схемы инструментов скопированы." -ForegroundColor Green

# 6. Патчинг стандартных ярлыков пользователя и автозагрузки
Write-Host "[5/5] Патчинг стандартных ярлыков Яндекс Браузера..." -ForegroundColor Yellow
$sh = New-Object -ComObject WScript.Shell
$links = @(
    "$env:USERPROFILE\Desktop\Приложения\Yandex.lnk",
    "$env:USERPROFILE\Desktop\Yandex.lnk",
    "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Yandex.lnk",
    "$env:APPDATA\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\Yandex.lnk"
)
foreach ($l in $links) {
    if (Test-Path $l) {
        $sc = $sh.CreateShortcut($l)
        $sc.Arguments = "--remote-debugging-port=9222"
        $sc.Save()
    }
}
$regKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$propName = "YandexBrowserAutoLaunch_D7297474F82310BDF698616168B4BD58"
$currVal = (Get-ItemProperty $regKey -ErrorAction SilentlyContinue).$propName
if ($currVal -and ($currVal -notmatch "--remote-debugging-port=9222")) {
    $newVal = $currVal -replace '"C:\\Program Files\\Yandex\\YandexBrowser\\Application\\browser.exe"', '"C:\Program Files\Yandex\YandexBrowser\Application\browser.exe" --remote-debugging-port=9222'
    Set-ItemProperty -Path $regKey -Name $propName -Value $newVal
}
Write-Host "✓ Стандартные ярлыки и автозагрузка настроены на порт 9222 (основной профиль)." -ForegroundColor Green
Write-Host ""
Write-Host "====================================================" -ForegroundColor Cyan
Write-Host "  НАСТРОЙКА УСПЕШНО ЗАВЕРШЕНА!" -ForegroundColor Green
Write-Host "  Яндекс Браузер будет открываться с портом 9222" -ForegroundColor Cyan
Write-Host "  из любого вашего стандартного ярлыка (Панель задач, Рабочий стол)!" -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor Cyan
