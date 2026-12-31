# garigae 관리 서버 설치 마법사 (Windows)
#
# 하는 일: Python 확인 -> garigae 설치 -> 방화벽 -> 서버 시작(자동 실행 등록)
# 끝나면 브라우저에 설정 마법사가 열린다. 다시 실행하면 최신판으로 바꾼다.
# server-install.bat을 두 번 누르면 이 파일이 실행된다.
param(
    [int]$Port = 8787,
    # 묻지 않고 모두 '예'로 진행한다.
    [switch]$Yes
)
$ErrorActionPreference = "Stop"

$Source = "https://github.com/MartinDog/garigae/archive/refs/heads/main.zip"
if ($env:GARIGAE_SOURCE) { $Source = $env:GARIGAE_SOURCE }
$Windows = ($env:OS -eq "Windows_NT")
if ($env:GARIGAE_HOME) { $Root = $env:GARIGAE_HOME } else { $Root = Join-Path $env:LOCALAPPDATA "garigae" }
$Venv = Join-Path $Root "venv"
if ($Windows) { $VenvPython = Join-Path $Venv "Scripts\python.exe" } else { $VenvPython = Join-Path $Venv "bin/python" }

function Step([int]$Number, [string]$Text) {
    Write-Host ""
    Write-Host "[$Number/4] $Text" -ForegroundColor Cyan
}

function Fail([string]$Text) {
    Write-Host $Text -ForegroundColor Red
    exit 1
}

function Ask([string]$Question) {
    if ($Yes) { return $true }
    $answer = Read-Host "$Question [Y/n]"
    return ($answer -eq "" -or $answer -match "^[yY예]")
}

# 3.9 이상인 Python이면 그 실행 파일의 경로를, 아니면 $null을 돌려준다.
function Test-Python([string]$Exe, [string[]]$More) {
    try {
        $out = & $Exe @More -c "import sys; print(sys.executable if sys.version_info >= (3, 9) else '')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return ([string]$out).Trim() }
    } catch { }
    return $null
}

function Find-Python {
    $found = Test-Python "py" @("-3")
    if ($found) { return $found }
    foreach ($name in @("python", "python3")) {
        $found = Test-Python $name @()
        if ($found) { return $found }
    }
    # 방금 설치해서 아직 PATH에 없는 경우
    foreach ($base in @($env:LOCALAPPDATA, $env:ProgramFiles)) {
        if (-not $base) { continue }
        $pattern = Join-Path $base "Programs\Python\Python3*\python.exe"
        if ($base -eq $env:ProgramFiles) { $pattern = Join-Path $base "Python3*\python.exe" }
        foreach ($file in @(Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)) {
            $found = Test-Python $file.FullName @()
            if ($found) { return $found }
        }
    }
    return $null
}

Write-Host "garigae 관리 서버 설치 마법사"
Write-Host "브라우저 확장이 가린 내역을 이 PC에 모아 현황판으로 보여 주는 서버를 설치합니다."

Step 1 "Python 확인"
$Python = Find-Python
if (-not $Python) {
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget -and (Ask "Python이 없습니다. 지금 설치할까요?")) {
        & winget install --exact --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
        $Python = Find-Python
    }
    if (-not $Python) {
        Fail "Python 3.9 이상이 필요합니다. https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행하세요."
    }
}
Write-Host "Python: $Python"

Step 2 "garigae 설치"
New-Item -ItemType Directory -Force -Path $Root | Out-Null
if (-not (Test-Path $VenvPython)) {
    & $Python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail "설치할 폴더를 준비하지 못했습니다: $Venv" }
}
& $VenvPython -m pip install --quiet --disable-pip-version-check --upgrade $Source
if ($LASTEXITCODE -ne 0) { Fail "garigae를 설치하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 실행하세요." }
# HTTPS 인증서를 만들 때 쓴다. 없어도 나머지는 동작하므로 실패해도 계속한다.
& $VenvPython -m pip install --quiet --disable-pip-version-check cryptography
if ($LASTEXITCODE -ne 0) { Write-Host "cryptography를 설치하지 못했습니다. HTTPS를 켜기 전에 다시 설치해야 합니다." }
$Version = & $VenvPython -m garigae --version
Write-Host "garigae $Version 을(를) $Root 에 설치했습니다."

Step 3 "방화벽"
Write-Host "다른 PC의 보고를 받으려면 이 PC의 방화벽에서 ${Port}번 포트를 열어야 합니다."
$Rule = "garigae-$Port"
$exists = $false
try {
    & netsh advfirewall firewall show rule name=$Rule | Out-Null
    $exists = ($LASTEXITCODE -eq 0)
} catch { }
if ($exists) {
    Write-Host "이미 열려 있습니다."
} elseif (Ask "방화벽을 열까요? 관리자 권한을 묻는 창이 뜹니다. 이 PC에서만 쓸 거면 n을 누르세요.") {
    try {
        $arguments = "advfirewall firewall add rule name=$Rule dir=in action=allow protocol=TCP localport=$Port profile=private,domain"
        $process = Start-Process -FilePath "netsh" -ArgumentList $arguments -Verb RunAs -WindowStyle Hidden -Wait -PassThru
        if ($process.ExitCode -ne 0) { throw "netsh" }
        Write-Host "방화벽을 열었습니다. (개인·도메인 네트워크)"
        Write-Host "이 PC의 네트워크가 '공용'으로 되어 있으면 보고가 막힙니다. Windows 설정에서 '개인 네트워크'로 바꾸세요."
    } catch {
        Write-Host "방화벽을 열지 못했습니다. 나중에 Windows 방화벽에서 ${Port}번 포트(TCP, 인바운드)를 직접 열어 주세요." -ForegroundColor Yellow
    }
} else {
    Write-Host "건너뜁니다."
}

Step 4 "서버 시작"
if ($Windows) { $Garigae = Join-Path $Venv "Scripts\garigae.exe" } else { $Garigae = Join-Path $Venv "bin/garigae" }
$code = 2
if (Ask "PC를 켤 때마다 자동으로 실행할까요?") {
    & $VenvPython -m garigae autostart on --port $Port
    $code = $LASTEXITCODE
    if ($code -eq 0) {
        Write-Host ""
        Write-Host "설치를 마쳤습니다. 명령은 $Garigae 입니다."
        exit 0
    }
    # 2는 이 운영체제에서 자동 실행을 등록할 수 없다는 뜻이다. 그때는 아래에서 직접 실행한다.
    if ($code -ne 2) { exit $code }
}
Write-Host "이 창을 닫으면 서버가 꺼집니다. 다시 켜려면: $Garigae serve"
& $VenvPython -m garigae serve --port $Port
exit $LASTEXITCODE
