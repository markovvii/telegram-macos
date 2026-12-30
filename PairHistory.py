"""Read-only comparison of the two test-only offline Windows packages on a disposable runner."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path, PureWindowsPath
import hashlib
import json
import ntpath
import os
import plistlib
import re
import shutil
import stat
import struct
import subprocess as sp
import sys
import tempfile
import time
import zipfile

REPO = "markovvii/telegram-macos"
BUILDS = {
    # CI run, CI commit, workflow slug, Telegram, Loom, Telegram-iOS.
    "earlier": ("52795847486", "b4abc2f372700158ede455878c1c046d43397d83", "sample-history",
                "1ab8929f2a201db4b37409d8fddf9116258a576a", "1be4d1119016d35a259ba3063980c4d4f13bc825",
                "4deeba4cc81a86e8358f359b431b8cfd9bd17845"),
    "later": ("52796340609", "5c09927ecfb9113a1a9b1771bf26bfb779ecc4a3", "current-sample",
              "9bc8f6b7297a90c2aa63fb8fff4e0fc549540675", "9c48ba6e678f4a544a60a46784b058c93dce2509",
              "f60d4c2546c93fd5fd5e303bdcbb4e7c66a5f61a"),
}
NAME = "Telegram-windows-x86_64"
ARCHIVE = NAME + ".zip"
ARTIFACT = "Windows-offline-sample-only"
CLOCK = time.monotonic
ROUTES = ("list", "listDown", "listHome", "open", "historyUp", "historyDown", "resize",
          "restore", "settings", "chats", "responsive")


def require(ok, code):
    if not ok:
        raise RuntimeError(code)


def runner():
    expected = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
                "GITHUB_REPOSITORY": REPO, "RUNNER_OS": "Windows", "ImageOS": "win22",
                "RUNNER_ARCH": "X64", "GITHUB_REF": "refs/heads/codex/qa28-sample-views"}
    require(sys.platform == "win32" and sys.maxsize > 2**32 and sys.getwindowsversion().build == 20348
            and all(os.getenv(k) == v for k, v in expected.items()), "runner")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    require(temp.is_dir() and temp.is_absolute() and temp.name.casefold() == "_temp", "temp")
    return temp


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(temp):
    # This is the only phase with a read-only Actions token. No application is opened here.
    base = temp / "pair-input"
    base.mkdir()
    prefix = f"repos/{REPO}/actions/"

    def api(route):
        return json.loads(sp.check_output(["gh", "api", prefix + route], timeout=60))

    for tag, (run, head, slug, *pins) in BUILDS.items():
        route = f"runs/{run}"
        job = api(route)
        require(str(job["id"]) == run and job["head_sha"] == head and job["event"] == "push"
                and job["head_branch"] == "codex/qa28-" + slug and job["conclusion"] == "success"
                and job["head_repository"]["full_name"] == REPO and job["repository"]["full_name"] == REPO
                and job["path"] == f".github/workflows/{slug}.yml", "run")
        artifact, = [a for a in api(route + "/artifacts")["artifacts"] if a["name"] == ARTIFACT]
        require(not artifact["expired"] and re.fullmatch(r"sha256:[0-9a-f]{64}", artifact["digest"])
                and artifact["workflow_run"]["head_sha"] == head
                and str(artifact["workflow_run"]["id"]) == run and isinstance(artifact["id"], int), "artifact")
        dest = base / (tag + ".zip")
        with dest.open("xb") as f:
            sp.run(["gh", "api", prefix + f"artifacts/{artifact['id']}/zip"], stdout=f, check=True, timeout=600)
        require(dest.stat().st_size == artifact["size_in_bytes"] and
                "sha256:" + digest(dest) == artifact["digest"], "outerDigest")
        receipt = dict(run=run, ci=head, artifact=artifact["id"], digest=artifact["digest"])
        (base / (tag + ".json")).write_text(json.dumps(receipt), encoding="ascii")
        print(tag, receipt)


def reserved(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def safe_entries(z):
    entries = z.infolist()
    require(0 < len(entries) <= 50000 and sum(e.file_size for e in entries) < 4 * (1 << 30), "zipSize")
    seen = set()
    for e in entries:
        name = e.filename
        parts = name.removesuffix("/").split("/")
        require(name == e.orig_filename and not re.search(r'[\\:*?"<>|\x00-\x1f]', name)
                and all(part not in ("", ".", "..") and part.rstrip(". ") == part
                        and not reserved(part) for part in parts)
                and name.rstrip("/").casefold() not in seen and not (e.flag_bits & 1)
                and not stat.S_ISLNK(e.external_attr >> 16), "zipPath")
        seen.add(name.rstrip("/").casefold())
    return entries


def unpack(temp, tag, work):
    base = temp / "pair-input"
    outer = base / (tag + ".zip")
    receipt = json.loads((base / (tag + ".json")).read_bytes())
    run, head, _, source, loom, ios = BUILDS[tag]
    require(receipt["run"] == run and receipt["ci"] == head
            and receipt["digest"] == "sha256:" + digest(outer), "source")
    with zipfile.ZipFile(outer) as z:
        require({e.filename for e in safe_entries(z)} == {ARCHIVE, "revisions", "SHA256SUMS", "driver.patch"},
                "unexpectedArtifacts")
        require(all(z.getinfo(n).file_size < 16384 for n in ("revisions", "SHA256SUMS", "driver.patch")), "metadata")
        require(z.read("revisions").decode("ascii").splitlines() ==
                [f"SOURCE {source}", f"LOOM {loom}", f"IOS {ios}", "SAMPLE 1"], "sampleManifest")
        patch = z.read("driver.patch").decode("ascii").splitlines()
        target = "tools/package-app/package.py"
        require([line for line in patch if line.startswith("diff --git ")] == [f"diff --git a/{target} b/{target}"]
                and not any(line.startswith(("new file ", "deleted file ", "rename ", "old mode ", "new mode "))
                            for line in patch), "driverFile")
        before, = [line[1:].strip() for line in patch if line.startswith("-") and not line.startswith("--- ")]
        after, = [line[1:].strip() for line in patch if line.startswith("+") and not line.startswith("+++ ")]
        require(before == 'run(sys.executable, "-B", self.script, "--configuration", configuration, "--engine", engine, *jobs)'
                and after == before.replace("self.script,", 'self.script, "--sample-account",'), "driverChange")
        raw = Path(z.extract(ARCHIVE, work))
        inner = digest(raw)
        require(z.read("SHA256SUMS").decode("ascii").splitlines() == [inner + "  " + ARCHIVE], "packageDigest")
    app = work / NAME
    files = {}
    with zipfile.ZipFile(raw) as z:
        for e in safe_entries(z):
            require(e.filename.startswith(NAME + "/"), "zipRoot")
            if e.is_dir():
                continue
            with z.open(e) as part:
                expected = hashlib.file_digest(part, "sha256").hexdigest()
            path = Path(z.extract(e, work))
            require(path.resolve().is_relative_to(app) and digest(path) == expected, "fileMismatch")
            files[path] = expected
    exe = app / "Telegram.exe"
    dll = app / "loom_gpui.dll"
    for path in (exe, dll):
        require(path in files, "payload")
        with path.open("rb") as f:
            header = f.read(2048)
        offset, = struct.unpack_from("<I", header, 60)
        require(header[:2] == b"MZ" and header[offset:offset+6] == b"PE\0\0\x64\x86", "x64")
    require("DataFolder" not in plistlib.loads((app / "Info.plist").read_bytes()), "productionFolder")
    receipt.update(telegram=source, loom=loom, ios=ios, package=inner, exe=files[exe], renderer=files[dll],
                   files=len(files), sample=True)
    return exe, files, receipt


def shell():
    return str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")


def restricted():
    system = Path(os.environ["SystemRoot"])
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PROGRAMFILES", "PROGRAMDATA", "PATH", "PATHEXT",
        "COMSPEC", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEPATH", "HOMEDRIVE",
        "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "NUMBER_OF_PROCESSORS", "ALLUSERSPROFILE",
        "COMMONPROGRAMFILES", "PSMODULEPATH", "PUBLIC", "OS", "USERNAME", "COMPUTERNAME", "USERDOMAIN"}}
    env["PATH"] = str(system / "System32") + ";" + str(system)
    return env


def sample_env(work):
    env = restricted()
    env.pop("PSMODULEPATH", None)
    home = work / "home"
    for key, part in (("USERPROFILE", "."), ("APPDATA", "AppData/Roaming"), ("LOCALAPPDATA", "AppData/Local"),
                      ("TEMP", "Temp"), ("TMP", "Temp")):
        d = home / part
        d.mkdir(exist_ok=True, parents=True)
        env[key] = str(d)
    env.update(HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):], TG_OFFLINE_SEED_CHATS="100")
    return env


def block_network(exe, tag):
    # Deny every shipped executable. Keep rules until this disposable VM is discarded.
    script = r"""
$ErrorActionPreference = 'Stop'
if (Get-Process -Name Telegram -ErrorAction SilentlyContinue) { exit 2 }
if ((Get-Service MpsSvc).Status -ne 'Running') { exit 3 }
$profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore)
if ($profiles.Count -ne 3 -or @($profiles | Where-Object {
        $_.Enabled -ne 'True' -or $_.AllowLocalFirewallRules -eq 'False'
    }).Count -gt 0) { exit 4 }
$files = @(Get-ChildItem -LiteralPath $env:QA_FOLDER -Filter '*.exe' -Recurse -File)
if (!($files.FullName -contains $env:QA_EXE)) { exit 5 }
$i = 0
foreach ($f in $files) {
    $id = $env:QA_PREFIX + $i
    New-NetFirewallRule -Name $id -DisplayName $id -Program $f.FullName -Direction Outbound -Profile Any -Action Block | Out-Null
    $r = Get-NetFirewallRule -Name $id -PolicyStore ActiveStore
    if ($r.Enabled -ne 'True' -or $r.Action -ne 'Block' -or $r.Direction -ne 'Outbound' -or
        ($r | Get-NetFirewallApplicationFilter).Program -ne $f.FullName) { exit 6 }
    $i++
}
Write-Output $i
"""
    env = dict(restricted(), QA_FOLDER=str(exe.parent), QA_EXE=str(exe), QA_PREFIX="SampleIsolation-" + tag + "-")
    p = sp.run([shell(), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
               capture_output=True, timeout=100)
    require(p.returncode == 0, "firewall" + str(p.returncode))
    return int(p.stdout.strip())


# Read only our process's current UIA subtree. No history label, value, screenshot or
# window text is returned. Runtime IDs are used in memory solely to track viewport motion.
UIA = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$proc = Get-Process -Id ([int]$env:PAIR_PID)
$types = [System.Windows.Automation.ControlType]
$element = [System.Windows.Automation.AutomationElement]
$invokePattern = [System.Windows.Automation.InvokePattern]::Pattern
$selectPattern = [System.Windows.Automation.SelectionItemPattern]::Pattern
$cache = New-Object System.Windows.Automation.CacheRequest
foreach ($property in @($element::ProcessIdProperty, $element::BoundingRectangleProperty,
                        $element::ControlTypeProperty, $element::IsOffscreenProperty,
                        $element::IsEnabledProperty, $element::HasKeyboardFocusProperty)) {
    $cache.Add($property)
}
function Confirm-Window([IntPtr]$handle) {
    $proc.Refresh()
    if ($proc.HasExited -or $proc.MainWindowHandle -ne $handle) { throw 'window' }
}
function Read-Window([IntPtr]$handle, [string]$action) {
    $script:stage = 1
    Confirm-Window $handle
    $root = $element::FromHandle($handle)
    if ($root.Current.ProcessId -ne $proc.Id) { throw 'owner' }
    $area = $root.Current.BoundingRectangle
    if ($area.Width -lt 400 -or $area.Height -lt 320) { throw 'bounds' }
    $script:stage = 2
    $scope = $cache.Activate()
    try {
        $nodes = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                               [System.Windows.Automation.Condition]::TrueCondition)
    } finally { $scope.Dispose() }
    $row = @{seen=0; rowCount=0; seed=0; target=0; headers=0; editors=0; focusEdit=0
             settingsTab=0; chatsTab=0; settingsMarkers=0; accepted=0; method=0
             width=[int]$area.Width; height=[int]$area.Height; numbered=@(); groups=@()
             candidates=0; selectionAvailable=0; invokedAvailable=0; left=0}
    $targets = @()
    $markers = @{}
    $top = @{}
    $numbers = @()
    $groups = @()
    $rail = 0
    $headerX = @()
    $editorX = @()
    $width = $area.Width
    $height = $area.Height
    $script:stage = 3
    foreach ($node in $nodes) {
        try {
            $v = $node.Cached
            if ($v.ProcessId -ne $proc.Id -or $v.IsOffscreen) { continue }
            $r = $v.BoundingRectangle
            if ($r.Width -lt 2 -or $r.Height -lt 2 -or !$area.IntersectsWith($r)) { continue }
            $x = $r.Left - $area.Left
            $y = $r.Top - $area.Top
            $kind = $v.ControlType
            $row.seen++
            if ($kind -eq $types::Group -or $kind -eq $types::Pane -or $kind -eq $types::DataItem -or $kind -eq $types::Custom) {
                if ($x -gt $width * 0.11 -and $r.Width -gt $width * 0.32 -and $r.Height -lt $height * 0.32 -and
                    $y -ge $height * 0.04 -and $y -lt $height * 0.94) {
                    $groups += @{id=($node.GetRuntimeId() -join '.'); x=[int]$x; y=[int]$y; h=[int]$r.Height; w=[int]$r.Width}
                }
                continue
            }
            if ($kind -eq $types::Edit -or $kind -eq $types::Document) {
                if ($v.HasKeyboardFocus) { $row.focusEdit++ }
                if ($y -gt $height * 0.5) { $editorX += $x }
                continue
            }
            $isTab = $kind -eq $types::RadioButton -or $kind -eq $types::TabItem
            $isButton = $kind -eq $types::Button -or $kind -eq $types::ListItem
            if (!$isTab -and !$isButton -and $kind -ne $types::Text) { continue }
            # Evaluate only left-pane control names and the title button at the top.
            if (!$isTab -and $x -gt $width * 0.14) {
                if ($isButton -and $y -lt $height * 0.10 -and $r.Width -gt 75 -and
                    $node.Current.Name -match '^The Number 0(,|$)') { $headerX += $x }
                continue
            }
            $n = $node.Current.Name
            if (!$n) { continue }
            $key = $null
            if ($isTab -and $n -match '^Settings(,|$)') { $key='settings'; $row.settingsTab++ }
            if ($isTab -and $n -match '^Chats(,|$)') { $key='chats'; $row.chatsTab++ }
            if ($n -match '^(General|Notifications and Sounds|Privacy and Security|Data and Storage|Chat Settings|Language|Appearance|Chat Folders|My Profile|Advanced|Devices|Stickers and Emoji)(,|$)') {
                $markers[$Matches[1]] = 1
            }
            if ($isButton -and $r.Width -gt 120 -and $x -lt $width * 0.09) {
                if ($n -match '^(Lab Channel|Lab Group|Alice Cooper|Saved Messages|My Notes)(,|$)') {
                    $top[$Matches[1]]=1
                    $row.rowCount++
                    $rail = [Math]::Max([double]$rail, [double]($x+$r.Width))
                } elseif ($n -match '^[A-Za-z]+,? Number ([0-9]{1,2})(,|$)') {
                    $index = [int]$Matches[1]
                    $numbers += $index
                    $row.rowCount++
                    $rail = [Math]::Max([double]$rail, [double]($x+$r.Width))
                    if ($index -eq 0 -and $n -match '^The Number 0(,|$)') { $key='open'; $row.target++ }
                }
            }
            if ($key -and $action -eq $key -and $v.IsEnabled) { $targets += $node }
        } catch [System.Windows.Automation.ElementNotAvailableException] { continue }
    }
    $script:stage = 4
    $row.seed = $top.Count
    $row.settingsMarkers = $markers.Count
    $row.numbered = @($numbers | Sort-Object -Unique)
    $row.left = [int]$rail
    $row.headers = @($headerX | Where-Object { $_ -ge $rail - 3 }).Count
    $row.editors = @($editorX | Where-Object { $_ -ge $rail - 3 }).Count
    $row.groups = @($groups | Where-Object { $_.x -ge $rail - 3 } | Sort-Object -Property { $_.y })
    $row.candidates = $targets.Count
    if ($targets.Count -eq 1) {
        $script:stage = 5
        Confirm-Window $handle
        $target = $targets[0]
        $now = $target.Current
        $live = $now.ProcessId -eq $proc.Id -and $now.IsEnabled -and !$now.IsOffscreen -and $area.IntersectsWith($now.BoundingRectangle)
        if ($action -eq 'open') {
            $live = $live -and $row.seed -ge 2 -and $row.target -eq 1 -and $row.editors -eq 0 -and
                    $now.Name -match '^The Number 0(,|$)' -and ($now.ControlType -eq $types::Button -or $now.ControlType -eq $types::ListItem)
        } else {
            $live = $live -and $now.Name -match ('^'+$action+'(,|$)') -and
                    ($now.ControlType -eq $types::RadioButton -or $now.ControlType -eq $types::TabItem)
        }
        if ($live) {
            $script:stage = 6
            $invoke = $null
            $select = $null
            if ($target.TryGetCurrentPattern($invokePattern, [ref]$invoke)) { $row.invokedAvailable=1 }
            if ($target.TryGetCurrentPattern($selectPattern, [ref]$select)) { $row.selectionAvailable=1 }
            if ($select -and $action -ne 'open') { $select.Select(); $row.method=2; $row.accepted=1 }
            elseif ($invoke) { $invoke.Invoke(); $row.method=1; $row.accepted=1 }
            elseif ($select) { $select.Select(); $row.method=2; $row.accepted=1 }
        }
    }
    return $row
}
$index=0
$end=[DateTime]::UtcNow.AddMinutes(6)
while ([DateTime]::UtcNow -lt $end) {
    $file = Join-Path $env:PAIR_MAIL ($index.ToString()+'.in')
    while (!(Test-Path -LiteralPath $file)) {
        if ($proc.HasExited -or [DateTime]::UtcNow -gt $end) { exit 0 }
        Start-Sleep -Milliseconds 18
    }
    $parts=[IO.File]::ReadAllText($file).Trim().Split(' ')
    try {
        $answer = Read-Window ([IntPtr]([long]$parts[0])) $parts[1]
        $json = ConvertTo-Json -InputObject $answer -Depth 5 -Compress
    } catch {
        $json = ConvertTo-Json -Compress -InputObject @{error=[int]$script:stage; line=[int]$_.InvocationInfo.ScriptLineNumber}
    }
    $out = Join-Path $env:PAIR_MAIL ($index.ToString()+'.out')
    [IO.File]::WriteAllText(($out+'.tmp'),$json)
    [IO.File]::Move(($out+'.tmp'),$out)
    $index++
}
"""


class Reader:
    def __init__(self, process, work):
        self.mail = work / "poll"
        self.mail.mkdir()
        self.index = 0
        env = dict(restricted(), PAIR_PID=str(process.pid), PAIR_MAIL=str(self.mail))
        self.pipe = sp.Popen([shell(), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", UIA],
                             env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)

    def poll(self, hwnd, action="read"):
        base = self.mail / str(self.index)
        self.index += 1
        base.with_suffix(".tmp").write_text(f"{hwnd} {action}", encoding="ascii")
        base.with_suffix(".tmp").rename(base.with_suffix(".in"))
        answer = base.with_suffix(".out")
        until = CLOCK() + 14
        while not answer.is_file():
            if self.pipe.poll() is not None:
                raise BrokenPipeError
            if CLOCK() > until:
                raise TimeoutError
            time.sleep(.025)
        return json.loads(answer.read_text(encoding="utf-8-sig"))

    def close(self):
        if self.pipe.poll() is None:
            self.pipe.terminate()
            self.pipe.wait(timeout=5)


class Window:
    def __init__(self, process):
        self.process, self.hwnd = process, None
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
        self.send = bind("SendMessageTimeoutW", ct.c_ssize_t, h, wt.UINT, wt.WPARAM, wt.LPARAM,
                         wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t))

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
        # SWP_NOMOVE | NOZORDER | NOACTIVATE | NOOWNERZORDER | ASYNCWINDOWPOS
        return bool(self.active() and self.setpos(self.hwnd, None, 0, 0, *size, 0x4216))

    def key(self, key):
        vk, scan = {"pageUp": (0x21, 0x49), "pageDown": (0x22, 0x51),
                    "home": (0x24, 0x47), "end": (0x23, 0x4F)}[key]
        down = 1 | (scan << 16) | (1 << 24)
        return bool(self.active() and self.post(self.hwnd, 0x100, vk, down) and self.owned(self.hwnd)
                    and self.post(self.hwnd, 0x101, vk, down | 0xC0000000))

    def ping(self):
        reply = ct.c_size_t()
        return bool(self.owned(self.hwnd) and self.send(self.hwnd, 0, 0, 0, 0x23, 1200, ct.byref(reply)))

    def close(self):
        if self.owned(self.hwnd):
            self.post(self.hwnd, 0x10, 0, 0)


def at_top(r):
    return r["seed"] >= 2 and r["target"] == 1 and {0, 1}.issubset(r["numbered"]) and not r["settingsMarkers"]


def in_chat(r):
    return r["headers"] == 1 and r["editors"] >= 1


def shape(row):
    return tuple((g["y"], g["h"], g["w"]) for g in row["groups"])


def identities(row):
    return {g["id"] for g in row["groups"] if g["id"]}


def shift(a, b):
    # Compare only the area between the title and composer. Reject a list scroll or resize.
    x, y = identities(a), identities(b)
    ga, gb = shape(a), shape(b)
    shared = len(x & y)
    same_box = all(a[k] == b[k] for k in ("width", "height", "left", "numbered"))
    observed = same_box and min(len(ga), len(gb)) >= 3 and in_chat(a) and in_chat(b)
    changes = abs(len(ga) - len(gb)) + sum(max(abs(p-q) for p, q in zip(u, v)) > 3 for u, v in zip(ga, gb))
    by_id = observed and min(len(x), len(y)) >= 3 and shared * 2 < min(len(x), len(y))
    by_geometry = observed and changes >= max(3, min(len(ga), len(gb)) // 2)
    return dict(observed=observed, commonIds=shared, byId=by_id, byGeometry=by_geometry,
                changedRows=changes, changed=by_id or by_geometry)


def returned(a, b, c):
    forward, backward = shift(a, b), shift(b, c)
    if not forward["changed"] or not backward["changed"] or not shift(a, c)["observed"]:
        return False
    x, y = identities(a), identities(c)
    restored_ids = min(len(x), len(y)) >= 3 and len(x & y) * 4 >= max(len(x), len(y)) * 3
    return ((forward["byId"] and backward["byId"] and restored_ids)
            or (forward["byGeometry"] and backward["byGeometry"] and shift(a, c)["changedRows"] == 0))


def summary(r):
    if not r:
        return {}
    values = {k: int(r[k]) for k in ("seen", "rowCount", "seed", "target", "headers", "editors",
                                     "settingsTab", "chatsTab", "settingsMarkers", "width", "height", "left")}
    return dict(values, numbers=[int(n) for n in r["numbered"]], groupCount=len(r["groups"]))


class Probe:
    def __init__(self, window, reader, report, started):
        self.win, self.reader, self.report = window, reader, report
        self.started, self.deadline = started, started + 225
        self.last = None
        self.pings = []
        self.errors = 0
        self.samples = 0
        self.reader_stages = {}

    def ping(self):
        since = CLOCK()
        success = self.win.ping()
        self.pings.append([round(1000 * (since - self.started)), success, round(1000 * (CLOCK() - since))])
        return success

    def sample(self, action="read"):
        if CLOCK() > self.deadline:
            raise TimeoutError
        if not self.win.active():
            raise InterruptedError
        if not self.ping():
            if len(self.pings) >= 3 and not any(p[1] for p in self.pings[-3:]):
                raise RuntimeError("noWindowReply")
            return None
        r = self.reader.poll(self.win.hwnd, action)
        if not self.win.active():
            raise InterruptedError
        if not r or "error" in r or not r.get("seen"):
            self.errors += 1
            where = str(int(r.get("error", 0))) + "/" + str(int(r.get("line", 0)))
            self.reader_stages[where] = self.reader_stages.get(where, 0) + 1
            return None
        self.last = r
        self.samples += 1
        return r

    def wait(self, test, seconds=9, history=False):
        stop = min(self.deadline, CLOCK() + seconds)
        previous = None
        while CLOCK() < stop:
            row = self.sample()
            if row and test(row):
                key = (tuple(row["numbered"]), row["seed"], row["headers"], row["editors"],
                       row["settingsMarkers"], row["width"], row["height"])
                if history:
                    key += (shape(row), tuple(sorted(identities(row))))
                if key == previous:
                    return row
                previous = key
            else:
                previous = None
            time.sleep(.23)
        return None

    def record(self, name, state, since, **facts):
        event = dict(status=state, ms=round((CLOCK()-since)*1000), at=round((CLOCK()-self.started)*1000),
                     view=summary(self.last), **facts)
        self.report["steps"][name] = event
        print(name, state, event["ms"], event["view"].get("rowCount"), event["view"].get("groupCount"))

    def activate(self, name, until):
        since = CLOCK()
        r = self.sample(name)
        if not r or not r["accepted"]:
            self.record(name, "unavailable", since, candidates=int(r["candidates"]) if r else None,
                        actionRead=bool(r))
            return None
        row = self.wait(until, 15)
        self.record(name, "pass" if row else "failed", since,
                    via="selection" if r["method"] == 2 else "invoke")
        return row

    def list_scroll(self, baseline):
        since = CLOCK()
        if baseline["focusEdit"]:
            self.record("listDown", "unavailable", since, focusEdit=True)
            return baseline
        # The first Page Down may only create the keyboard highlight at the bottom of the visible page.
        def advanced(r):
            return (not r["editors"] and len(r["numbered"]) >= 2 and min(r["numbered"]) > 0
                    and max(r["numbered"]) > max(baseline["numbered"]))
        moved = None
        count = 0
        for i in range(2):
            if not self.win.key("pageDown"):
                break
            count += 1
            moved = self.wait(advanced, 2.5 if i == 0 else 6)
            if moved:
                break
        self.record("listDown", "pass" if moved else ("failed" if count else "unavailable"), since, keys=count)
        since = CLOCK()
        if count and self.win.key("home"):
            top = self.wait(lambda r: at_top(r) and not in_chat(r))
            self.record("listHome", "pass" if top and moved else ("unconfirmed" if top else "failed"), since)
            return top
        return self.wait(at_top, 3)

    def history_scroll(self):
        since = CLOCK()
        base = self.wait(lambda r: in_chat(r) and len(r["groups"]) >= 3, 7, True)
        if not base:
            self.record("historyUp", "unavailable", since, stableGroups=False)
            return
        if not self.win.key("pageUp"):
            self.record("historyUp", "unavailable", since, keySent=False)
            return
        changed = self.wait(lambda r: shift(base, r)["changed"], 7, True)
        self.record("historyUp", "pass" if changed else "unconfirmed", since, keySent=True,
                    delta=shift(base, changed or self.last))
        if not changed:
            return
        since = CLOCK()
        if not self.win.key("pageDown"):
            self.record("historyDown", "unavailable", since, keySent=False)
            return
        back = self.wait(lambda r: returned(base, changed, r), 7, True)
        self.record("historyDown", "pass" if back else "unconfirmed", since, keySent=True,
                    delta=shift(changed, back or self.last), residual=shift(base, back or self.last))

    def resize(self, test):
        since = CLOCK()
        base = self.wait(test, 4)
        width, height = self.win.size()
        target = (width - 100, height - 46)
        if not base or target[0] < 730 or target[1] < 430:
            self.record("resize", "unavailable", since)
            return
        if not self.win.resize(target):
            self.record("resize", "unavailable", since, request=False)
            return
        def smaller(r):
            w, h = self.win.size()
            return test(r) and w < width - 25 and h < height - 10 and r["width"] < base["width"] - 20 and r["height"] < base["height"] - 8
        resized = self.wait(smaller, 7)
        self.record("resize", "pass" if resized else "failed", since, before=[width, height], now=self.win.size())
        since = CLOCK()
        def restored(r):
            w, h = self.win.size()
            return test(r) and abs(w-width) <= 2 and abs(h-height) <= 2 and r["width"] == base["width"] and r["height"] == base["height"]
        original = self.win.resize((width, height)) and self.wait(restored, 7)
        self.record("restore", "pass" if original and resized else ("unconfirmed" if original else "failed"),
                    since, now=self.win.size())

    def exercise(self):
        while not self.win.active():
            if self.win.process.poll() is not None or CLOCK() - self.started > 30:
                raise RuntimeError("noOwnedWindow")
            time.sleep(.14)
        self.report["windowMs"] = round((CLOCK()-self.started)*1000)
        base = self.wait(lambda r: at_top(r) and not in_chat(r), 65)
        self.record("list", "pass" if base else ("failed" if self.samples else "unavailable"), self.started)
        if not base:
            return
        top = self.list_scroll(base)
        opened = top and self.activate("open", in_chat)
        if opened:
            self.history_scroll()
        self.resize(in_chat if opened else lambda r: r["rowCount"] >= 2)
        settings = self.activate("settings", lambda r: r["settingsMarkers"] >= 2 and not r["numbered"])
        if settings or (self.last and self.last["chatsTab"] == 1 and not self.last["numbered"]):
            back = self.activate("chats", at_top)
            if back and opened and not in_chat(back):
                back = self.wait(lambda r: at_top(r) and in_chat(r), 4) or back
            self.report["sameChatOnReturn"] = bool(back and opened and in_chat(back))
            if back and opened and not in_chat(back):
                self.report["steps"]["chats"]["status"] = "unconfirmed"
            if back and not settings:
                self.report["steps"]["chats"]["status"] = "unconfirmed"
        since = CLOCK()
        sample = self.wait(lambda r: bool(r["seen"]), 6)
        self.record("responsive", "pass" if sample and self.ping() else "failed", since)


def run_one(temp, tag, work, report):
    exe, files, receipt = unpack(temp, tag, work)
    report["input"] = receipt
    report["blockedPrograms"] = block_network(exe, tag)
    require(report["blockedPrograms"] == sum(f.suffix.lower() == ".exe" for f in files), "programCount")
    fixtures, root = work / "fixtures", work / "profile"
    fixtures.mkdir()
    require(not root.exists() and not any(fixtures.iterdir()), "freshProfile")
    env = sample_env(work)
    args = [str(exe), "--sample", str(fixtures), "--day", "--root", str(root), "--size", "1160,800"]
    started = CLOCK()
    proc = sp.Popen(args, cwd=exe.parent, env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    win = reader = probe = None
    try:
        win = Window(proc)
        reader = Reader(proc, work)
        probe = Probe(win, reader, report, started)
        probe.exercise()
    finally:
        report["unexpectedExit"] = proc.poll() is not None
        try:
            if probe is not None:
                report.update(pings=probe.pings, samples=probe.samples, readerErrors=probe.errors,
                              readerStages=probe.reader_stages,
                              last=summary(probe.last), lastPing=probe.ping() if win.owned(win.hwnd) else False)
            if win is not None:
                win.close()
            try:
                proc.wait(timeout=5)
                report["terminatedForCleanup"] = False
            except sp.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
                report["terminatedForCleanup"] = True
        finally:
            if reader is not None:
                reader.close()
        report["profileCreated"] = (root / "telegram.folder").is_file()
        report["durationMs"] = round(1000 * (CLOCK()-started))
        report["unchangedFiles"] = all(f.is_file() and digest(f) == h for f, h in files.items())
        require(report["unchangedFiles"], "changedFiles")


def compare(pair):
    comparison = {}
    for step in ROUTES:
        left, right = (pair[tag]["steps"][step] for tag in BUILDS)
        a, b = left["status"], right["status"]
        comparison[step] = dict(earlier=a, later=b, bothVerified=a == b == "pass",
                                lostEvidence=a == "pass" and b != "pass")
    return comparison


def run(temp):
    require(not os.getenv("GH_TOKEN") and not os.getenv("GITHUB_TOKEN"), "tokenScope")
    dest = temp / "pair-report"
    dest.mkdir()
    pair = {}
    for tag in BUILDS:
        result = pair[tag] = dict(steps={name: {"status": "blocked"} for name in ROUTES})
        try:
            with tempfile.TemporaryDirectory(prefix="sample-" + tag + "-", dir=temp, ignore_cleanup_errors=True) as d:
                run_one(temp, tag, Path(d), result)
        except Exception as e:
            # Never include exception text, executable output, environment, paths or accessibility labels.
            trace = []
            at = e.__traceback__
            while at:
                if Path(at.tb_frame.f_code.co_filename).name == "PairHistory.py":
                    trace.append(at.tb_lineno)
                at = at.tb_next
            result["error"] = dict(type=type(e).__name__, lines=trace)
            if type(e) is RuntimeError and re.fullmatch(r"[a-zA-Z0-9]{1,48}", str(e)):
                result["error"]["reason"] = str(e)
        result["pingTimeouts"] = sum(not ok for _, ok, _ in result.get("pings", []))
        result["healthy"] = bool(not result.get("error") and not result.get("unexpectedExit", True)
                                 and result.get("lastPing") and result.get("profileCreated")
                                 and result.get("unchangedFiles"))
        result["verified"] = bool(result["healthy"] and result["pingTimeouts"] == 0
                                  and all(v["status"] == "pass" for v in result["steps"].values()))
        print(tag, "healthy", result["healthy"], "all steps verified", result["verified"], result.get("error", {}))
        (dest / (tag + ".json")).write_text(json.dumps(result, indent=2), encoding="ascii")
    comparison = compare(pair)
    inputs = [p.get("input", {}) for p in pair.values()]
    distinct = all(inputs[0].get(k) and inputs[1].get(k) and inputs[0][k] != inputs[1][k] for k in ("exe", "package"))
    verified = bool(distinct and all(r["verified"] for r in pair.values()))
    report = dict(verified=verified, distinctPackages=bool(distinct), routes=comparison,
                  timeUnit="ms including UIA polling and settling", seedChats=100)
    (dest / "comparison.json").write_text(json.dumps(report, indent=2), encoding="ascii")
    print(json.dumps(report))
    return 0 if verified else 1


if __name__ == "__main__":
    options = sys.argv[1:]
    require(options in (["fetch"], ["run"]), "mode")
    root = runner()
    if options == ["fetch"]:
        fetch(root)
    else:
        sys.exit(run(root))
