# Removes startup and the desktop shortcut. Your data is kept unless you ask otherwise.
param([switch]$DeleteMyData)
$root = $PSScriptRoot
& (Join-Path $root '.venv\Scripts\python.exe') -m shadow stop
if (Get-ScheduledTask -TaskName 'SHADOW' -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName 'SHADOW' -Confirm:$false }
Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('Desktop')) 'SHADOW.lnk') -ErrorAction SilentlyContinue
if ($DeleteMyData) {
    if ((Read-Host 'This permanently deletes SHADOW memories, keys and backups. Type DELETE to continue') -ceq 'DELETE') { Remove-Item -LiteralPath (Join-Path $root 'data') -Recurse -Force; 'Data deleted.' } else { 'Data kept.' }
} else { "SHADOW no longer starts. Your data is still in $(Join-Path $root 'data')." }
