# Rebuilds what is not in Git: Python, its packages and the speech models. About 700 MB is downloaded.
# Needs any Python 3 on this laptop once, to fetch uv. Every package must match a hash in requirements.lock.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
function Invoke-Step([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE) { throw "$Program stopped with code $LASTEXITCODE" }
}
if (Test-Path (Join-Path $root '.venv')) { throw 'There is already a .venv folder here. Rename it first if you want to rebuild.' }

$bootstrap = Join-Path $root 'runtime\bootstrap'
$uv = Join-Path $bootstrap 'Scripts\uv.exe'
if (-not (Test-Path $uv)) {
    Invoke-Step 'py' @('-3', '-m', 'venv', $bootstrap)
    Invoke-Step (Join-Path $bootstrap 'Scripts\python.exe') @('-m', 'pip', 'install', '--quiet', 'uv==0.14.0')
}
$env:UV_PYTHON_INSTALL_DIR = Join-Path $root 'runtime\python'
if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $root 'runtime\uv-cache' }
$python = Join-Path $root '.venv\Scripts\python.exe'
Invoke-Step $uv @('python', 'install', '3.12.16', '--no-bin', '--no-registry')
Invoke-Step $uv @('venv', '--python', '3.12.16', '--managed-python', (Join-Path $root '.venv'))
Invoke-Step $uv @('pip', 'install', '--python', $python, '--require-hashes', '--only-binary', ':all:', '-r', (Join-Path $root 'requirements.lock'))
Invoke-Step $python @((Join-Path $root 'get_models.py'))
'Ready. Next: check.py runs all tests, install.ps1 installs SHADOW.'
