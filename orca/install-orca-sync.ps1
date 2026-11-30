# SpoolSync -> OrcaSlicer installer (served by SpoolSync at /orca-tools/install.ps1).
# Run in PowerShell:  irm __SERVER__/orca-tools/install.ps1 | iex
# Installs to %LOCALAPPDATA%\SpoolSync, starts the profile sync now and at every log-on,
# and copies the post-processing line for Orca to the clipboard. No admin needed.
& {
    $ErrorActionPreference = "Stop"
    $Server = "__SERVER__"
    $Token = $env:SPOOLSYNC_TOKEN
    $Dir = Join-Path $env:LOCALAPPDATA "SpoolSync"
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null

    # optional: a PC folder whose gcode is uploaded to the printer automatically
    #   $env:SPOOLSYNC_GCODE_DIR='C:\path\to\folder'; irm __SERVER__/orca-tools/install.ps1 | iex
    $SettingsFile = Join-Path $Dir "settings.json"
    $Settings = @{}
    if (Test-Path $SettingsFile) {
        try { (Get-Content $SettingsFile -Raw | ConvertFrom-Json).psobject.Properties | ForEach-Object { $Settings[$_.Name] = $_.Value } } catch {}
    }
    if ($env:SPOOLSYNC_GCODE_DIR) {
        if (-not (Test-Path -LiteralPath $env:SPOOLSYNC_GCODE_DIR -PathType Container)) { throw "Folder not found: $env:SPOOLSYNC_GCODE_DIR" }
        $Settings["gcode_folder"] = $env:SPOOLSYNC_GCODE_DIR
    }
    $Settings | ConvertTo-Json | Set-Content -Path $SettingsFile -Encoding UTF8

    foreach ($f in "spoolsync-orca-sync.py", "spoolsync-check.py") {
        Invoke-WebRequest -UseBasicParsing "$Server/orca-tools/$f" -OutFile (Join-Path $Dir $f)
    }

    # find Python (py launcher first, then python)
    $PyExe = $null
    foreach ($cmd in "py", "python") {
        if (Get-Command $cmd -ErrorAction SilentlyContinue) {
            try { $PyExe = (& $cmd -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1).Trim() } catch {}
            if ($PyExe -and (Test-Path $PyExe)) { break } else { $PyExe = $null }
        }
    }
    if (-not $PyExe) { throw "Python wasn't found. Install it from python.org (tick 'Add python.exe to PATH') and run this again." }
    $PyW = Join-Path (Split-Path $PyExe) "pythonw.exe"
    if (-not (Test-Path $PyW)) { $PyW = $PyExe }

    $TokenArg = ""
    if ($Token) { $TokenArg = " --token $Token" }
    $SyncScript = Join-Path $Dir "spoolsync-orca-sync.py"
    $SyncArgs = "`"$SyncScript`" --server $Server$TokenArg"

    # stop an older copy, then start at log-on (Startup folder shortcut) and right now
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*spoolsync-orca-sync*" } |
        ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
    $Lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "SpoolSync Orca sync.lnk"
    $Shell = New-Object -ComObject WScript.Shell
    $S = $Shell.CreateShortcut($Lnk)
    $S.TargetPath = $PyW
    $S.Arguments = $SyncArgs
    $S.WorkingDirectory = $Dir
    $S.Description = "Keeps OrcaSlicer's SpoolSync filament profiles up to date"
    $S.Save()

    Write-Host ""
    Write-Host "First sync:" -ForegroundColor Cyan
    & $PyExe $SyncScript --server $Server --once @(if ($Token) { "--token", $Token })
    Start-Process -FilePath $PyW -ArgumentList $SyncArgs -WorkingDirectory $Dir -WindowStyle Hidden

    # The Orca post-processing line is the same on every PC (Orca's cloud syncs process presets to
    # all of them): Windows' own cmd.exe runs this PC's spoolsync-check.cmd, or exits 0 where it
    # isn't installed (e.g. a work laptop), so an export is never blocked. Python's path, the server
    # and the token live in spoolsync-check.cmd on each PC (the sync helper writes it at start), not in the preset.
    $Check = '"C:\Windows\System32\cmd.exe" /d /c if not exist "%LOCALAPPDATA%\SpoolSync\spoolsync-check.cmd" (exit 0) else "%LOCALAPPDATA%\SpoolSync\spoolsync-check.cmd"'

    # SPOOLSYNC_QUIET: run by the BranchLab agent (dashboard update button) - leave the clipboard alone
    if (-not $env:SPOOLSYNC_QUIET) { try { Set-Clipboard -Value $Check } catch {} }
    Write-Host ""
    Write-Host "Done. The filament sync now runs in the background and at every log-on." -ForegroundColor Green
    Write-Host "Restart OrcaSlicer to see the 'SpoolSync - ...' filaments."
    if ($Settings["gcode_folder"]) {
        Write-Host "Gcode saved in $($Settings['gcode_folder']) (and its subfolders) is uploaded to the printer automatically." -ForegroundColor Green
    }
    Write-Host ""
    Write-Host "For the filament check, paste this (already on your clipboard) into Orca:" -ForegroundColor Cyan
    Write-Host "  Process -> Others -> Post-processing scripts"
    Write-Host "  $Check"
    Write-Host "  (The same line works on every PC: where SpoolSync isn't installed it does nothing.)"
    Write-Host ""
    Write-Host "Log: $Dir\orca-sync.log   To remove: delete '$Lnk' and the folder $Dir"
}
