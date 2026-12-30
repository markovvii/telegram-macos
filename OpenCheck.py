"""Exercise the actual outer ZIP after extraction with Windows' Expand-Archive."""
import os, subprocess as sp, sys, time
from pathlib import Path
import Buttons
from VerifyZip import NAME

assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and os.environ["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
assert os.environ["RUNNER_OS"]=="Windows"
out = Path(sys.argv[1]).resolve()
launcher=out/"Start.exe"
assert launcher.is_file()
app=out/NAME/"Telegram.exe"
trial=Path(os.environ["LOCALAPPDATA"])/"TelegramLoomTest"/"shortcuts-1ab8929f"
assert not trial.exists()
sp.run([str(launcher),"--verify"],cwd=out.parent,check=True,timeout=70)
Buttons.drive(launcher,"Сочетания клавиш без входа",dict(os.environ))
env=dict(os.environ,QA_EXECUTABLE=str(app))
code=r"""
$ErrorActionPreference='Stop'
$target = 0
for ($n = 0; $n -lt 100; $n++) {
    $apps = @(Get-Process -Name Telegram -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:QA_EXECUTABLE })
    if ($apps.Count -gt 1) { throw 'Multiple running copies' }
    if ($apps.Count -eq 1 -and $apps[0].MainWindowHandle -ne 0) {
        $p=$apps[0]
        if ($target -ne $p.Id) {
            $target = $p.Id
            $found = $n
            $atWindow = [math]::Round(([DateTime]::Now - $p.StartTime).TotalMilliseconds)
            $clock = [Diagnostics.Stopwatch]::StartNew()
            $startCpu = $p.TotalProcessorTime.TotalSeconds
            $firstMemory = $p.WorkingSet64
        }
        if (($n - $found) -ge 18) {
            $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$target").CommandLine
            $expected = '--open settings.shortcuts --root "' + (Join-Path $env:LOCALAPPDATA 'TelegramLoomTest\shortcuts-1ab8929f') + '"'
            if (!$cmd.EndsWith($expected) -or !$p.Responding) { throw 'Incorrect arguments or unresponsive window' }
            "The verified client responded with a real top-level window on the requested clean profile."
            $p.Refresh()
            $duration = $clock.Elapsed.TotalSeconds
            $cpu = $p.TotalProcessorTime.TotalSeconds - $startCpu
            $data = [ordered]@{
                scenario = 'Telegram.exe main process, settings.shortcuts, signed out, Windows Server 2022 CI'
                observedWindowByMs = $atWindow
                observedSeconds = [math]::Round($duration, 3)
                cpuSeconds = [math]::Round($cpu, 3)
                firstWindowWorkingSet = $firstMemory
                lastWindowWorkingSet = $p.WorkingSet64
                peakWorkingSet = $p.PeakWorkingSet64
                privateBytes = $p.PrivateMemorySize64
                logicalCores = [Environment]::ProcessorCount
                responding = $p.Responding
            }
            try {
                Add-Type -AssemblyName UIAutomationClient
                Add-Type -AssemblyName UIAutomationTypes
                $ui = [System.Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
                if ($ui.Current.ProcessId -eq $p.Id) {
                    $bounds = $ui.Current.BoundingRectangle
                    $items = $ui.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
                    $visible = @()
                    foreach ($node in $items) {
                        $item=$node.Current
                        if ($item.ProcessId -eq $p.Id -and !$item.IsOffscreen -and $item.Name -and $item.BoundingRectangle.Width -gt 3 -and $item.BoundingRectangle.Height -gt 3 -and $bounds.IntersectsWith($item.BoundingRectangle)) {
                            $visible += $item.Name
                        }
                    }
                    $data['nodesInWindow'] = $items.Count
                    $data['namedVisible'] = @($visible | Sort-Object -Unique).Count
                }
            } catch { $data['uiaUnavailable'] = $true }
            $data | ConvertTo-Json | Set-Content -Encoding Ascii -LiteralPath (Join-Path $env:RUNNER_TEMP 'checks\shortcuts-memory.json')
            if ($p.CloseMainWindow() -and $p.WaitForExit(7000)) {
                if ($p.ExitCode -ne 0) { throw 'The shortcuts-settings client returned an error on close' }
                "Window closed."
            } else {
                "Window requested to close. The runner will discard the rest of the session."
            }
            exit 0
        }
    }
    Start-Sleep -Milliseconds 500
}
throw 'Did not find a stable responding main window of Telegram.exe'
"""
sp.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",code], env=env, timeout=100, check=True)
assert (trial/"telegram.folder").is_file()
assert not (trial.parent/"1ab8929f").exists()
print("Keyboard shortcuts button created only the expected separate directory.")
