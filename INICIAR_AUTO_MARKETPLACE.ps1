param(
    [switch]$Tunel
)

$ErrorActionPreference = "Stop"
$Raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogDir = Join-Path $Raiz "logs"
$Out = Join-Path $LogDir "panel_8090.out"
$Err = Join-Path $LogDir "panel_8090.err"
$UrlLocal = "http://127.0.0.1:8090"

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
Set-Location $Raiz

$listener = Get-NetTCPConnection -LocalPort 8090 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $listener) {
    $python = Join-Path $Raiz ".venv\Scripts\python.exe"
    $pythonOk = Test-Path -LiteralPath $python
    if ($pythonOk) {
        try { & $python --version *> $null } catch { $pythonOk = $false }
    }
    if (-not $pythonOk) {
        $python = "C:\Users\percy\AppData\Local\Programs\Python\Python310\python.exe"
        if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python.exe -ErrorAction Stop).Source }
        $env:PYTHONPATH = "D:\proyectos\chambatex\.venv\Lib\site-packages;$Raiz\.venv\Lib\site-packages"
    }

    $env:AM_HOST = "0.0.0.0"
    $env:AM_ALLOWED_HOSTS = ""
    $proc = Start-Process -FilePath $python -ArgumentList @("-u", "app.py") -WorkingDirectory $Raiz `
        -WindowStyle Hidden -RedirectStandardOutput $Out -RedirectStandardError $Err -PassThru
    Start-Sleep -Seconds 3
    $listener = Get-NetTCPConnection -LocalPort 8090 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $listener) {
        Write-Host "Auto Marketplace no pudo iniciar. Revisa: $Err" -ForegroundColor Red
        exit 1
    }
    Write-Host "Auto Marketplace iniciado. PID: $($proc.Id)" -ForegroundColor Green
} else {
    Write-Host "Auto Marketplace ya estaba activo. PID: $($listener.OwningProcess)" -ForegroundColor Yellow
}

$chrome = (Get-Command chrome.exe -ErrorAction SilentlyContinue).Source
if (-not $chrome) {
    $candidatos = @(
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
    )
    $chrome = $candidatos | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if ($chrome) { Start-Process -FilePath $chrome -ArgumentList "$UrlLocal/cargar" }
else { Start-Process "$UrlLocal/cargar" }

if ($Tunel) {
    $cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
    $tunnel = Get-Process cloudflared -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($tunnel) {
        Write-Host "Cloudflared ya está activo. Usa la URL que muestra su ventana." -ForegroundColor Yellow
    } elseif (Test-Path -LiteralPath $cloudflared) {
        Start-Process -FilePath $cloudflared -ArgumentList @("tunnel", "--no-autoupdate", "--url", $UrlLocal)
        Write-Host "Cloudflared iniciado en una ventana separada. Copia la URL trycloudflare.com que aparezca." -ForegroundColor Green
    } else {
        Write-Host "No encontré cloudflared en: $cloudflared" -ForegroundColor Red
    }
}
