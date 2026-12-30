param(
    [ValidateSet("Install", "Disable", "Enable")]
    [string]$Mode = "Install"
)

$ErrorActionPreference = "Stop"
$taskName = "Naukri Recommended Jobs Auto Apply"

if ($Mode -in @("Disable", "Enable")) {
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if (-not $task) {
        throw "Scheduled task not found: $taskName. Run this script without -Mode to install it first."
    }

    if ($Mode -eq "Disable") {
        Disable-ScheduledTask -TaskName $taskName | Out-Null
        $task = Get-ScheduledTask -TaskName $taskName
        if ($task.State -eq "Running") {
            Stop-ScheduledTask -TaskName $taskName
            Write-Output "Scheduled runs disabled and the active task was stopped."
        }
        else {
            Write-Output "Scheduled runs disabled. No active task needed stopping."
        }
        Write-Output "Re-enable scheduled runs with -Mode Enable."
    }
    else {
        Enable-ScheduledTask -TaskName $taskName | Out-Null
        Write-Output "Scheduled runs enabled."
    }
    return
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$scriptPath = Join-Path $projectRoot "src\naukri_automation\apply_jobs.py"

if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Python environment not found: $pythonPath"
}
if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) {
    throw "Automation script not found: $scriptPath"
}

$action = New-ScheduledTaskAction `
    -Execute $pythonPath `
    -Argument "`"$scriptPath`"" `
    -WorkingDirectory $projectRoot
$triggers = @(
    New-ScheduledTaskTrigger -Daily -At "9:00AM"
    New-ScheduledTaskTrigger -Daily -At "12:00PM"
    New-ScheduledTaskTrigger -Daily -At "4:00PM"
)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $taskName `
    -Description "Processes Naukri job recommendation tabs three times daily." `
    -Action $action `
    -Trigger $triggers `
    -Settings $settings `
    -Principal $principal `
    -Force | Out-Null

Write-Output "Registered daily runs at 9:00 AM, 12:00 PM, and 4:00 PM local time."
