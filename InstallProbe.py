"""Verify an independently authenticated Dec 30 artifact on a fresh hosted runner.

Run before any client or other installation tests. No account is created. On
failure leave the machine to its normal disposal, never try a fallback cleanup.
"""
import ctypes
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

STEM = "Telegram-windows-x86_64"
ZIP, SETUP = STEM + ".zip", STEM + "-setup.exe"
CURRENT = r"Software\Microsoft\Windows\CurrentVersion"
APP = CURRENT + r"\Uninstall\{E33FB9D9-1BD1-41DA-84A1-2FBBD8555101}_is1"
OWNER = r"Software\Telegram Desktop Loom\Setup"
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
BUILD = [
    "Client 1ab8929f2a201db4b37409d8fddf9116258a576a",
    "Loom 1be4d1119016d35a259ba3063980c4d4f13bc825",
    "Telegram-iOS (public loom-macos-pin) 4deeba4cc81a86e8358f359b431b8cfd9bd17845",
    "Windows x64, Swift 6.4.4, Release, unsigned, unofficial test build",
]


class Refused(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Refused(reason)


def runner():
    required = {
        "GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_REPOSITORY": "markovvii/telegram-macos", "RUNNER_OS": "Windows",
        "ImageOS": "win22", "RUNNER_ARCH": "X64",
    }
    require(sys.platform == "win32" and all(os.getenv(k) == v for k, v in required.items()),
            "requires a disposable GitHub-hosted Windows 2022 runner in the expected repository")
    require(sys.getwindowsversion().build == 20348 and sys.maxsize > 2**32
            and os.getenv("USERNAME", "").lower() == "runneradmin"
            and os.getenv("GITHUB_RUN_ID", "").isdigit(), "unexpected Windows runner")
    temp = Path(os.environ["RUNNER_TEMP"])
    require(temp.name.lower() == "_temp" and temp.parent.name.lower() == "a",
            "unexpected runner scratch location")
    return local_directory(temp)


def plain(path):
    info = path.lstat()
    require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, "reparse point")
    return info


def local_directory(path):
    require(path.is_absolute() and re.fullmatch(r"[a-zA-Z]:", path.drive)
            and ".." not in path.parts and path.resolve(strict=True) == path, "unsafe directory")
    for part in (path, *path.parents):
        require(stat.S_ISDIR(plain(part).st_mode), "expected a local directory")
    return path


def ordinary_file(path):
    info = plain(path)
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unexpected file type or link")
    return info


def shell_folder(code):
    result = ctypes.create_unicode_buffer(260)
    # CSIDL_FLAG_DONT_VERIFY avoids creating shell folders on a fresh machine.
    require(ctypes.windll.shell32.SHGetFolderPathW(None, code | 0x4000, None, 0, result) == 0,
            "cannot identify the Windows shell folders")
    return Path(result.value)


def absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise Refused("unexpected existing path")


def reg(hive, view, key, name=None):
    import winreg
    try:
        with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as opened:
            return True if name is None else winreg.QueryValueEx(opened, name)[0]
    except FileNotFoundError:
        return None


def check_registry(app=None):
    import winreg
    found = False
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            def read(key, name=None):
                return reg(hive, view, key, name)
            for key in (r"Software\Classes\tg", r"Software\Classes\org.telegram.LinkHandler.tg",
                        r"Software\org.telegram.LinkHandler", r"Software\Telegram Desktop",
                        CURRENT + r"\App Paths\Telegram.exe"):
                require(read(key) is None, "existing Telegram registration")
            for key, name in ((r"Software\RegisteredApplications", "Telegram"),
                              (CURRENT + r"\Run", "org.telegram.Autostart"),
                              (CURRENT + r"\Explorer\StartupApproved\Run", "org.telegram.Autostart")):
                require(read(key, name) is None, "existing Telegram integration")
            if app is None or hive != winreg.HKEY_CURRENT_USER:
                require(not read(APP) and not read(OWNER), "existing installation record")
                continue
            if read(OWNER):
                require(all(Path(read(OWNER, n) or "") == app for n in ("Folder", "Accounts")),
                        "another installation owns the setup records")
            if not read(APP):
                continue
            command = read(APP, "UninstallString")
            program = str(app / "unins000.exe")
            require(read(APP, "DisplayName") == "Telegram" and command in (program, '"' + program + '"')
                    and Path(read(APP, "InstallLocation") or "") == app
                    and read(OWNER),
                    "installation records do not match this probe")
            found = True
    require(found == (app is not None), "missing installation record")


def check_clean(app=None):
    runner()
    local, roaming = shell_folder(28), shell_folder(26)
    require(local_directory(local) == Path(os.environ["LOCALAPPDATA"])
            and local_directory(roaming) == Path(os.environ["APPDATA"]),
            "redirected AppData")
    # Inspect entry names only. Inno can ask the client to erase a marked
    # %LOCALAPPDATA%\Telegram Desktop Loom during uninstall (telegram.iss:502).
    for base in (local, roaming, local.parent / "LocalLow", local / "Programs", local / "Packages",
                 Path(os.environ["ProgramFiles"]), Path(os.environ["ProgramFiles(x86)"]),
                 Path(os.environ["ProgramData"]), shell_folder(16), shell_folder(11),
                 shell_folder(2), shell_folder(7), shell_folder(23), shell_folder(25)):
        try:
            with os.scandir(base) as entries:
                require(not any("telegram" in item.name.lower() for item in entries),
                        "Telegram profile, shortcut or installation detected")
        except FileNotFoundError:
            require(base not in (local, roaming), "missing AppData")
    check_registry(app)
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = r"""
    $ErrorActionPreference = 'Stop'
    if (Get-Process -Name '*telegram*') { exit 3 }
    foreach ($root in 'HKCU:\Software', 'HKLM:\Software', 'HKLM:\Software\WOW6432Node') {
        $key = "$root\Microsoft\Windows\CurrentVersion\Uninstall"
        if (Test-Path -LiteralPath $key) {
            foreach ($entry in Get-ChildItem -LiteralPath $key) {
                if ($entry.PSChildName -eq '{E33FB9D9-1BD1-41DA-84A1-2FBBD8555101}_is1') { continue }
                if ($entry.PSChildName -like '*telegram*' -or $entry.GetValue('DisplayName') -like '*telegram*') { exit 4 }
            }
        }
    }
    exit 0
    """
    status = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    require(status.returncode == 0, f"process or installed-app check failed ({status.returncode})")
    absent(local / "Telegram Desktop Loom")


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def file_hash(path):
    ordinary_file(path)
    with path.open("rb") as stream:
        return digest(stream)


def verify_input(source):
    local_directory(source)
    for name in ("SHA256SUMS", "Build.txt"):
        require(ordinary_file(source / name).st_size <= 4096, "oversized metadata")
    build = (source / "Build.txt").read_text("utf-8-sig").splitlines()
    require(len(build) == 5 and build[:4] == BUILD and re.fullmatch(r"Workflow [0-9]+", build[4]),
            "unexpected build")
    lines = (source / "SHA256SUMS").read_text("ascii").splitlines()
    require(len(lines) == 2, "unexpected checksums")
    for name in (ZIP, SETUP):
        require(file_hash(source / name) + "  " + name in lines, "package checksum mismatch")
    hashes = {}
    with zipfile.ZipFile(source / ZIP) as archive:
        for item in archive.infolist():
            path = item.filename
            if path == STEM + "/":
                continue
            root, _, relative = path.partition("/")
            parts = relative.rstrip("/").split("/")
            require(root == STEM and not any(p in ("", ".", "..") or "\\" in p or ":" in p
                    or p.endswith((" ", ".")) for p in parts), "invalid ZIP path")
            if item.is_dir():
                continue
            require(relative not in hashes and not relative.lower().startswith(("unins000.", ".telegram-update")),
                    "duplicate or reserved ZIP entry")
            with archive.open(item) as stream:
                hashes[relative] = digest(stream)
    core = {"Telegram.exe", "Info.plist", "swiftCore.dll", "call_engine.dll", "call_media.dll",
            "loom_gpui.dll", "loom_media.dll", "tinyasr.dll", "tlottie.dll", "en.lproj/Localizable.strings"}
    require(core <= hashes.keys() and len({p.casefold() for p in hashes}) == len(hashes),
            "incomplete or ambiguous ZIP")
    print(f"Verified both package hashes and {len(hashes)} ZIP files")
    return hashes


def installed_files(root):
    files = set()
    def visit(folder):
        for path in folder.iterdir():
            if stat.S_ISDIR(plain(path).st_mode):
                visit(path)
            else:
                ordinary_file(path)
                files.add(path.relative_to(root).as_posix())
    visit(local_directory(root))
    return files


def guard(path):
    with path.open("xb") as stream:
        stream.write(b"Keep this unrelated file.\r\n")
    before = ordinary_file(path)
    def verify():
        after = ordinary_file(path)
        require(after.st_ino == before.st_ino and after.st_mtime_ns == before.st_mtime_ns
                and path.read_bytes() == b"Keep this unrelated file.\r\n", "a guard file changed")
    return verify


def invoke(program, work, extra=()):
    ordinary_file(program)
    result = subprocess.run([program, *SILENT, *extra], cwd=work, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
    require(result.returncode == 0, f"installer or uninstaller exit code {result.returncode}")


def main():
    temp = runner()
    require(len(sys.argv) == 2, "expected the absolute path to the verified artifact directory")
    check_clean()
    source = Path(sys.argv[1])
    hashes = verify_input(source)
    work = local_directory(Path(tempfile.mkdtemp(prefix="Inno check ", dir=temp)))
    outside = guard(work / "keep-outside.txt")
    app = work / "Test program"
    absent(app)
    check_clean()
    invoke(source / SETUP, work, ["/SP-", "/LANG=en", "/NOICONS", "/MERGETASKS=!desktopicon",
                                  "/NOCLOSEAPPLICATIONS", "/NORESTARTAPPLICATIONS", f"/DIR={app}"])
    outside()
    check_clean(app)
    actual = installed_files(app)
    extra = actual - hashes.keys()
    require({"unins000.exe", "unins000.dat"} <= extra <= {"unins000.exe", "unins000.dat", "unins000.msg"}
            and hashes.keys() <= actual, "installed file set differs from ZIP")
    for name, expected in hashes.items():
        require(file_hash(app / name) == expected, "installed bytes differ from ZIP")
    print(f"Installed {len(hashes)} identical files, Telegram.exe SHA256 {hashes['Telegram.exe']}")
    # Inno refuses a nonempty new target. Place the inside guard only now.
    inside = guard(app / "keep-inside.txt")
    check_clean(app)
    local_directory(app)
    absent(app / ".telegram-update")
    invoke(app / "unins000.exe", work)
    deadline = time.monotonic() + 90
    while True:
        outside()
        inside()
        if {p.name for p in app.iterdir()} == {"keep-inside.txt"}:
            break
        require(time.monotonic() < deadline, "installed files remain")
        time.sleep(0.25)
    check_clean()
    outside()
    inside()
    print("PASS: native uninstall removed the installation and both guard files survived")


if __name__ == "__main__":
    try:
        main()
    except Refused as exc:
        sys.exit(f"STOP: {exc}")
    except Exception as exc:
        frame, lines = exc.__traceback__, []
        while frame:
            if frame.tb_frame.f_code.co_filename == __file__:
                lines.append(str(frame.tb_lineno))
            frame = frame.tb_next
        sys.exit(f"STOP: {type(exc).__name__} at lines {','.join(lines)}")
