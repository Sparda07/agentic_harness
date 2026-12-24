# Puts an "AI Content Studio" icon on the desktop. Double-click it to start the harness and open the Studio
# (if it already runs, it only opens the Studio). Remove the icon to undo; nothing else is changed.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath("Desktop")
$shell = New-Object -ComObject WScript.Shell
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"

function New-StudioShortcut($name, $script, $window, $icon, $tip) {
    # WScript.Shell cannot save a file name with Bangla letters, so save under a plain name and rename it.
    $temp = Join-Path $desktop "ai-studio-shortcut.tmp.lnk"
    $link = $shell.CreateShortcut($temp)
    $link.TargetPath = $ps
    $link.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle $window -File `"$root\$script`""
    $link.WorkingDirectory = $root
    $link.IconLocation = $icon
    $link.Description = $tip
    $link.Save()
    Move-Item -LiteralPath $temp -Destination (Join-Path $desktop "$name.lnk") -Force
}

New-StudioShortcut "AI Content Studio" "start.ps1" "Minimized" "$root\studio\app\favicon.ico" "Start AI Content Studio"
New-StudioShortcut "AI Content Studio বন্ধ" "stop.ps1" "Hidden" "$env:SystemRoot\System32\shell32.dll,27" "Stop AI Content Studio"

Write-Host "Desktop icons made: 'AI Content Studio' (start) and 'AI Content Studio বন্ধ' (stop) in $desktop"
