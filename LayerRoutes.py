"""Visible, signed-out routes for the isolated Windows runner. No desktop capture."""
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import plistlib
import queue
import shutil
import subprocess as sp
import sys
import tempfile
import time
import threading

# One UIA client per process. Each poll reacquires the live subtree of that HWND.
# Only counts cross the test mailbox. Never invoke Close (it can be the window button).
_UIA = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$stageFile=Join-Path $env:POLL_FOLDER 'stage'
function Mark([int]$n) { [IO.File]::WriteAllText($stageFile, [string]$n) }
Mark 1
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$proc = Get-Process -Id ([int]$env:WATCH_PID)
$button = [System.Windows.Automation.ControlType]::Button
$pattern = [System.Windows.Automation.InvokePattern]::Pattern

Mark 2
$i=0
$timeout=[DateTime]::UtcNow.AddSeconds(100)
while ([DateTime]::UtcNow -lt $timeout) {
    $msg = Join-Path $env:POLL_FOLDER ($i.ToString() + '.in')
    while (!(Test-Path -LiteralPath $msg)) {
        if ($proc.HasExited -or ([DateTime]::UtcNow -gt $timeout)) { exit 0 }
        Start-Sleep -Milliseconds 20
    }
    $line=[IO.File]::ReadAllText($msg).Trim()
    try {
        $parts = $line.Split(' ')
        $hwnd = [IntPtr]([long]$parts[0])
        $proc.Refresh()
        if ($proc.HasExited -or $proc.MainWindowHandle -ne $hwnd) { throw 'window' }
        Mark 3
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
        Mark 4
        if ($root.Current.ProcessId -ne $proc.Id) { throw 'owner' }
        $area = $root.Current.BoundingRectangle
        Mark 5
        $nodes = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                               [System.Windows.Automation.Condition]::TrueCondition)
        Mark 6
        $labels = @()
        $targets = @()
        foreach ($node in $nodes) {
            try {
            $v = $node.Current
            if ($v.ProcessId -ne $proc.Id -or $v.IsOffscreen -or !$v.Name) { continue }
            $r = $v.BoundingRectangle
            if ($r.Width -lt 3 -or $r.Height -lt 3 -or !$area.IntersectsWith($r)) { continue }
            $name = ($v.Name -replace '\s+', ' ').Trim()
            $labels += $name
            if ($v.ControlType -eq $button -and $name -eq 'Proxy Settings') {
                $targets += $node
            }
            } catch [System.Windows.Automation.ElementNotAvailableException] {continue}
        }
        Mark 7
        $login = ($labels -match 'Please confirm your country code|Log in (to Telegram )?by QR Code|Log in by phone number|Open Telegram on your phone') -or
                 (($labels -contains 'Phone country code') -and ($labels -contains 'Phone number'))
        $keys = 0
        foreach ($item in @('Open Info','Edit Last Message','Toggle Camera')) {
            if ($labels -like "*$item*") { $keys++ }
        }
        $settings = 0
        foreach ($item in @('Power Saving Mode','Check Spelling While Typing','Show Calls Tab')) {
            if ($labels -like "*$item*") { $settings++ }
        }
        $add = [bool]($labels -match '\bAdd Proxy\b')
        $empty = [bool]($labels -match 'Your saved proxy list will be here')
        $options = [bool]($labels -match 'Disable proxy|Use custom proxy|Use system proxy settings|^Proxy$')
        $modal = ($add -and ($empty -or $options)) -or ($empty -and $options)
        $clear = !$add -and !$empty -and !$options
        $can = $false
        $invoked = $false
        if ($targets.Count -eq 1 -and $clear -and $targets[0].Current.IsEnabled) {
            $target = $targets[0]
            $invoke = $null
            try { $can = $target.TryGetCurrentPattern($pattern, [ref]$invoke) }
            catch { $can = $false }
            if ($can -and $parts[1] -eq 'open') {
                $now = $target.Current
                if (!$proc.HasExited -and $now.ProcessId -eq $proc.Id -and $now.IsEnabled -and
                    !$now.IsOffscreen -and $now.ControlType -eq $button -and
                    $now.Name.Trim() -eq 'Proxy Settings' -and $area.IntersectsWith($now.BoundingRectangle)) {
                    $invoke.Invoke()
                    $invoked = $true
                }
            }
        }
        $row = @{
            named = $labels.Count
            form = [bool]$login
            shortcuts = (($labels -match 'Shortcuts') -and $keys -ge 2)
            general = (($labels -match 'General Settings') -and $settings -ge 2)
            proxyLabel = ($labels -contains 'Proxy Settings')
            buttons = $targets.Count
            can = $can
            invoked = $invoked
            modal = $modal
            clear = $clear
        }
        Mark 8
        $json=($row | ConvertTo-Json -Compress)
    } catch { $json='{}' }
    $p=Join-Path $env:POLL_FOLDER ($i.ToString()+'.out')
    [IO.File]::WriteAllText(($p+'.tmp'),$json)
    [IO.File]::Move(($p+'.tmp'),$p)
    $i++
}
"""


class _Reader:
    def __init__(self, pid):
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        shell_env = {k: v for k, v in os.environ.items() if k.upper() in {
            "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "TEMP", "TMP", "COMSPEC", "PROGRAMFILES", "PROGRAMDATA", "PATH", "PATHEXT",
            "PROCESSOR_ARCHITECTURE","HOMEPATH","HOMEDRIVE","PSMODULEPATH","PROCESSOR_IDENTIFIER",
            "ALLUSERSPROFILE","USERDOMAIN","USERNAME","PUBLIC","COMPUTERNAME","COMMONPROGRAMFILES"
        }}
        self.mailbox = Path(tempfile.mkdtemp(prefix='poll-',dir=Path(os.environ["RUNNER_TEMP"])))
        self.batch = 0
        self.pipe = sp.Popen([str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _UIA],
                             stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                             env=dict(shell_env, WATCH_PID=str(pid),POLL_FOLDER=str(self.mailbox)))

    def poll(self, hwnd, invoke, timeout):
        base = self.mailbox / str(self.batch)
        self.batch += 1
        base.with_suffix(".tmp").write_text(str(hwnd)+(" open" if invoke else " read"), encoding="ascii")
        base.with_suffix(".tmp").rename(base.with_suffix(".in"))
        answer=base.with_suffix(".out")
        deadline=time.monotonic()+timeout
        while not answer.exists():
            if self.pipe.poll() is not None:
                raise BrokenPipeError
            if time.monotonic()>deadline:
                raise TimeoutError
            time.sleep(.025)
        return json.loads(answer.read_text(encoding="utf-8-sig"))

    def close(self):
        try:
            self.pipe.wait(timeout=.45)
        except (OSError, sp.TimeoutExpired):
            self.pipe.terminate()
            self.pipe.wait(timeout=3)
        shutil.rmtree(self.mailbox,ignore_errors=True)


class _Window:
    def __init__(self, process):
        u = ct.WinDLL("user32", use_last_error=True)

        def bind(name, result, *args):
            f = getattr(u, name)
            f.argtypes, f.restype = args, result
            return f

        h = wt.HWND
        self.front = bind("GetForegroundWindow", h)
        self.owner = bind("GetWindowThreadProcessId", wt.DWORD, h, ct.POINTER(wt.DWORD))
        self.visible = bind("IsWindowVisible", wt.BOOL, h)
        self.iconic = bind("IsIconic", wt.BOOL, h)
        self.rect = bind("GetWindowRect", wt.BOOL, h, ct.POINTER(wt.RECT))
        self.setpos = bind("SetWindowPos", wt.BOOL, h, h, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT)
        self.post = bind("PostMessageW", wt.BOOL, h, wt.UINT, wt.WPARAM, wt.LPARAM)
        self.ping = bind("SendMessageTimeoutW", ct.c_ssize_t, h, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t))
        self.process, self.hwnd = process, None

    def owned(self, hwnd):
        pid = wt.DWORD()
        return bool(hwnd and self.process.poll() is None and self.owner(hwnd, ct.byref(pid))
                    and pid.value == self.process.pid)

    def active(self):
        hwnd = self.front()
        if not self.owned(hwnd) or not self.visible(hwnd) or self.iconic(hwnd):
            return False
        if self.hwnd is None:
            self.hwnd = hwnd
        return hwnd == self.hwnd

    def size(self):
        r = wt.RECT()
        if not self.active() or not self.rect(self.hwnd, ct.byref(r)):
            raise InterruptedError
        return r.right - r.left, r.bottom - r.top

    def resize(self, size):
        # Async resize without moving, activating or changing the window order.
        return self.active() and self.setpos(self.hwnd, None, 0, 0, *size, 0x4216)

    def escape(self):
        # VK_ESCAPE, scan code 1. No global input or focus transfer.
        return bool(self.active() and self.post(self.hwnd, 0x100, 0x1B, 0x10001)
                    and self.owned(self.hwnd) and self.post(self.hwnd, 0x101, 0x1B, 0xC0010001))

    def maximize(self, yes):
        return bool(self.active() and self.post(self.hwnd, 0x112, 0xF030 if yes else 0xF120, 0))

    def close(self):
        if self.owned(self.hwnd):
            self.post(self.hwnd, 0x10, 0, 0)


def _exercise(window, reader, mode, result, cut, deadline):
    clock = time.monotonic
    start = clock()
    while not window.active():
        if window.process.poll() is not None or clock() - start > 15:
            return
        time.sleep(.15)
    result["windowSeen"] = True
    cut("window")
    appeared = clock()
    time.sleep(2.2)

    def sample(invoke=False):
        if clock() >= deadline:
            raise TimeoutError
        if not window.active():
            raise InterruptedError
        row = reader.poll(window.hwnd, invoke, min(12, deadline - clock()))
        if not window.active():
            raise InterruptedError
        if not row:
            result["uiaMisses"] += 1
            return {}
        result["samples"] += 1
        result["maxVisibleNames"] = max(result["maxVisibleNames"], row["named"])
        result["authFormSeen"] |= row["form"]
        result["proxyLabelSeen"] |= row["proxyLabel"]
        result["proxyButtonSeen"] |= row["buttons"] > 0
        result["proxyButtonInvokable"] |= row["can"]
        result["ambiguousProxy"] |= row["buttons"] > 1
        return row

    def base(row):
        if mode == "auth":
            return row["clear"] and (row["form"] or row["buttons"] == 1)
        return row[mode]

    def stable(test, seconds, pause=.22):
        until = min(deadline, clock() + seconds)
        previous = False
        while clock() < until:
            row = sample()
            ok = bool(row and test(row))
            if ok and previous:
                return True
            previous = ok
            time.sleep(pause)
        return False

    def vary(index, check):
        size = window.size()
        target = (size[0] - 71 - 18 * index, size[1] - 31)
        if min(target) < 300:
            return False
        for label, dimensions in (("resize", target), ("restore", size)):
            before = window.size()
            cut(label + str(index))
            result["resizeRequests"] += 1
            if not window.resize(dimensions):
                return False
            time.sleep(.36)
            if not stable(lambda row: window.size() != before and check(row), 3):
                return False
            result["resized"] += 1
            cut(label + "Done" + str(index))
        if window.size() != size:
            return False
        result["restored"] += 1
        return True

    result["routeReady"] = stable(base, 14 if mode == "auth" else 9)
    cut("ready")
    if not result["routeReady"]:
        return
    vary(1, base)
    if mode == "auth":
        # auth.root.loom exposes the button only after a failed network probe (10 s timeout).
        if stable(lambda r: base(r) and r["can"], max(2, appeared + 17 - clock()), pause=.65):
            for i in range(1, 4):
                cut("open" + str(i))
                result["proxyRequests"] += 1
                if not sample(True).get("invoked"):
                    break
                result["invokeAccepted"] += 1
                if not stable(lambda r: r["modal"], 4):
                    break
                result["proxyOpened"] += 1
                cut("modal" + str(i))
                if i == 1:
                    time.sleep(6.4)
                    result["panelAfterSixSeconds"] = bool(sample().get("modal"))
                    cut("held1")
                if i == 2:
                    vary(2, lambda r: r["modal"])
                if i == 3:
                    old = window.size()
                    cut("maximize")
                    if window.maximize(True):
                        time.sleep(.65)
                        result["maximized"] = stable(lambda r: r["modal"] and window.size()!=old, 3)
                        cut("maximized")
                        time.sleep(1.3)
                if not sample().get("modal"):
                    break
                cut("escape" + str(i))
                if not window.escape():
                    break
                result["escapeSent"] += 1
                if not stable(lambda r: base(r) and r["can"], 4):
                    break
                result["proxyReturned"] += 1
                cut("returned" + str(i))
                if i == 3 and result.get("maximized") and window.maximize(False):
                    time.sleep(.6)
                    result["unmaximized"] = stable(lambda r: base(r) and window.size()==old, 3)
                    cut("unmaximized")
    else:
        vary(2, base)
    time.sleep(.6)
    result["routeAtEnd"] = stable(base, 3)


def run(exe: Path, temp: Path, restricted: dict, mode: str, out: Path) -> dict:
    """One new profile. The caller owns persistence in out. drawCuts are cumulative line counts."""
    if (sys.platform != "win32" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("RUNNER_OS") != "Windows"
            or os.environ.get("GITHUB_REPOSITORY") != "markovvii/telegram-macos"):
        raise RuntimeError("Requires the disposable Windows runner")
    exe, temp = Path(exe).resolve(), Path(temp).resolve()
    if mode not in ("auth", "shortcuts", "general") or exe.name.lower() != "telegram.exe":
        raise ValueError("Unexpected route or executable")
    with (exe.parent / "Info.plist").open("rb") as f:
        if "DataFolder" in plistlib.load(f):
            raise ValueError("This package defaults to production")
    env = {k: v for k, v in restricted.items() if not k.upper().startswith("TELEGRAM_")}
    log = next((Path(v).resolve() for k, v in env.items() if k.upper() == "LOOM_DRAW_SUMMARY"), None)
    if log is not None and (temp not in log.parents or log.exists()):
        raise ValueError("Requires a fresh diagnostic file below temp")
    result = dict(windowSeen=False, routeReady=False, routeAtEnd=False, authFormSeen=False,
                  proxyLabelSeen=False, proxyButtonSeen=False,
                  proxyButtonInvokable=False, ambiguousProxy=False, proxyRequests=0, invokeAccepted=0,
                  proxyOpened=0, escapeSent=0, proxyReturned=0, resizeRequests=0, resized=0, restored=0,
                  samples=0, uiaMisses=0, maxVisibleNames=0, timedOut=False, lostForeground=False,
                  readerFailed=False, profileCreated=False, forcedStop=False, cleanExit=False, drawCuts={})

    def cut(label):
        if log is not None:
            try:
                with log.open("rb") as f:
                    result["drawCuts"][label] = sum(b.count(b"\n") for b in iter(lambda: f.read(65536), b""))
            except FileNotFoundError:
                result["drawCuts"][label] = 0
            except OSError:
                result["drawCuts"][label] = -1

    directory = Path(tempfile.mkdtemp(prefix="route-", dir=temp))
    root = directory / "profile"
    args = [str(exe), "--root", str(root), "--day"]
    if mode != "auth":
        args += ["--open", "settings." + mode]
    proc = window = reader = None
    started = time.monotonic()
    rejects = directory / "fallback.tsv"
    env["TG_RUST_UI_FALLBACK"] = str(rejects)
    warnings = {"textWarnings":0, "totalWarnings":0}
    def err_summary(pipe):
        with pipe:
            for line in pipe:
                warnings["textWarnings"] += int(b"Loom text:" in line)
                warnings["totalWarnings"] += 1
    monitor = None
    try:
        proc = sp.Popen(args, env=env, cwd=exe.parent, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.PIPE)
        monitor = threading.Thread(target=err_summary, args=(proc.stderr,), daemon=True)
        monitor.start()
        window = _Window(proc)
        reader = _Reader(proc.pid)
        _exercise(window, reader, mode, result, cut, started + (64 if mode == "auth" else 35))
    except (TimeoutError, queue.Empty):
        result["timedOut"] = True
    except InterruptedError:
        result["lostForeground"] = True
    except (OSError, ValueError):
        result["readerFailed"] = True
    finally:
        cut("beforeClose")
        result["unexpectedExit"] = proc is not None and proc.poll() is not None
        if proc is not None:
            if window is not None and window.owned(window.hwnd):
                ping_result=ct.c_size_t()
                result["responds"] = bool(window.ping(window.hwnd,0,0,0,2,500,ct.byref(ping_result)))
                window.close()
                time.sleep(.6)
                result["closedWindow"] = not window.owned(window.hwnd) or not window.visible(window.hwnd)
            try:
                proc.wait(timeout=5)
            except sp.TimeoutExpired:
                result["forcedStop"] = True
                proc.terminate()
                proc.wait(timeout=3)
            result["cleanExit"] = proc.returncode == 0 and not result["forcedStop"]
        if reader is not None:
            try: result["lastStage"]=int((reader.mailbox/"stage").read_text(encoding="utf-8-sig"))
            except (OSError,ValueError): result["lastStage"]=0
            reader.close()
        if monitor is not None:
            monitor.join(timeout=3)
            result["failedToDrain"]=monitor.is_alive()
        result.update(warnings)
        specific=("login page","airplane","animation","sprite","avatar","message","list","other")
        dropped=dict(prepare=0, surface=0, item=0, group=0, other=0, pending=0, child=0, missing=0, unsupported=0)
        dropped.update({"waiting"+flag.translate({32:None}).capitalize():0 for flag in specific})
        if rejects.is_file():
            for line in rejects.read_bytes().splitlines():
                why = line.partition(b"\t")[2].lower()
                kind=next((k for k in ("prepare","surface","item","group") if k.encode('ascii') in why[:22]),"other")
                dropped[kind]+=1
                for name in specific:
                    if ("pending "+name).encode("ascii") in why:dropped["waiting"+name.translate({32:None}).capitalize()]+=1
                for flag in ("pending","child","missing","unsupported"):
                    dropped[flag]+=int(flag.encode('ascii') in why)
        for k,v in dropped.items():result["events"+k.capitalize()]=v
        cut("exit")
        result["profileCreated"] = (root / "telegram.folder").is_file()
        result["elapsedMs"] = round(1000 * (time.monotonic() - started))
        shutil.rmtree(directory, ignore_errors=True)
    return result
