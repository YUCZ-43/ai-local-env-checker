# Build a local one-file netcheck.exe. Do not commit the executable.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "Installing netcheck and PyInstaller into the current Python environment."
python -m pip install -e ".[dev]" pyinstaller

Write-Host "Building a read-only one-file executable. This script does not change proxy or DNS settings."
python -m PyInstaller --noconfirm --clean --onefile --name netcheck --paths src src/netcheck/__main__.py

Write-Host "Local artifact: dist/netcheck.exe. Do not commit it."
