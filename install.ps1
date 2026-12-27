# Installs SHADOW for the current Windows user. No administrator rights are needed.
param([switch]$NoStartup)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw 'The Python environment is missing. Run build_env.ps1 first.' }

$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'SHADOW.lnk'))
$link.TargetPath = $python
$link.Arguments = '-m shadow open'
$link.WorkingDirectory = $root
$link.Description = 'Open the SHADOW HUD'
$link.Save()

if (-not $NoStartup) {
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action = New-ScheduledTaskAction -Execute $python -Argument '-m shadow run' -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $trigger.Delay = 'PT20S'
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName 'SHADOW' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Starts the SHADOW assistant at sign-in' -Force | Out-Null
}
'SHADOW is installed.'
