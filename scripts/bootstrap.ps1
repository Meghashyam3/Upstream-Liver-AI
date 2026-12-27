$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Set-Location -LiteralPath (Split-Path $PSScriptRoot)
if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'Use Windows x64.' }
$dir = Join-Path $PWD ".upstream"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
function Install-PortableTool($name, $url, $hash, $exe) {
    $target = Join-Path $dir $exe
    if (!(Test-Path -LiteralPath $target)) {
        Write-Host "Downloading $name..."
        $zip = Join-Path $dir "$name.zip"
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
        if (([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($zip))).Replace('-','')) -ne $hash) {throw "Invalid $name download checksum"}
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip,$dir)
        Remove-Item -LiteralPath $zip
    }
    if (!(Test-Path -LiteralPath $target)) {throw "$name not installed"}
}
$env:UV_PYTHON_INSTALL_DIR = Join-Path $dir "python"
$env:UV_CACHE_DIR = Join-Path $dir "cache"
$env:UV_PYTHON_INSTALL_BIN = '0'
$env:UV_LINK_MODE = 'copy'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONPATH = ''
$env:PYTHONHOME = ''
$env:VIRTUAL_ENV = ''
$env:NEXT_TELEMETRY_DISABLED = '1'
$lock = [IO.File]::Open((Join-Path $dir 'install.lock'),'OpenOrCreate','ReadWrite','None')
try {
    Install-PortableTool uv 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip' '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f' 'uv.exe'
    $uv = Join-Path $dir 'uv.exe'
    $py = Join-Path $dir 'env\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $py)) {
        & $uv venv --managed-python --python 3.12 .upstream/env
        if ($LASTEXITCODE) {throw 'Python installation failed'}
    }
    if ($args -notcontains '--stop') {
        Install-PortableTool node 'https://nodejs.org/dist/v22.24.0/node-v22.24.0-win-x64.zip' '4263b6f719b291ceec663d4416100e745429f3981e76eb97d362409e635e3366' 'node-v22.24.0-win-x64\node.exe'
    }
    $env:Path = (Join-Path $dir 'node-v22.24.0-win-x64') + ';' + $env:Path
    & $py -B scripts/launcher.py @args
    exit $LASTEXITCODE
} finally { $lock.Dispose() }
