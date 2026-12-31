"""Open QR Studio of the offline sample account in a real window on Windows and keep pictures of the screen."""
import ctypes, os, struct, subprocess, sys, tempfile, time, zlib
from ctypes import wintypes
from pathlib import Path
app, out, change = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
out.mkdir(parents=True, exist_ok=True)
WIDTH, HEIGHT = 1000, 660
user, gdi = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32")
user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
for name, back in (("GetDC", wintypes.HDC), ("FindWindowW", wintypes.HWND)):
    getattr(user, name).restype = back
gdi.CreateCompatibleDC.restype = wintypes.HDC
gdi.CreateCompatibleBitmap.restype = gdi.SelectObject.restype = wintypes.HANDLE
user.GetDC.argtypes = [wintypes.HWND]
user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi.CreateCompatibleDC.argtypes = gdi.DeleteDC.argtypes = [wintypes.HDC]
gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
gdi.DeleteObject.argtypes = [wintypes.HANDLE]
gdi.BitBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HANDLE, wintypes.UINT, wintypes.UINT, ctypes.c_char_p, ctypes.c_char_p, wintypes.UINT]
user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
user.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user.IsWindowVisible.argtypes = user.SetForegroundWindow.argtypes = [wintypes.HWND]
EACH = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def window(pid):
    found = []

    def each(handle, _):
        owner, area = wintypes.DWORD(), wintypes.RECT()
        user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        user.GetClientRect(handle, ctypes.byref(area))
        if owner.value == pid and user.IsWindowVisible(handle) and area.right > 600:
            found.append((handle, area.right, area.bottom))
        return True
    user.EnumWindows(EACH(each), 0)
    return found[0] if found else None


def place(handle):
    point = wintypes.POINT(0, 0)
    user.ClientToScreen(handle, ctypes.byref(point))
    return point.x, point.y


def picture(handle, file, size):
    (x, y), (w, h) = place(handle), size
    screen = user.GetDC(None)
    memory = gdi.CreateCompatibleDC(screen)
    bitmap = gdi.CreateCompatibleBitmap(screen, w, h)
    old = gdi.SelectObject(memory, bitmap)
    gdi.BitBlt(memory, 0, 0, w, h, screen, x, y, 0x00CC0020)
    gdi.SelectObject(memory, old)
    head = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    data = ctypes.create_string_buffer(w * h * 4)
    gdi.GetDIBits(memory, bitmap, 0, h, data, ctypes.create_string_buffer(head, 64), 0)
    gdi.DeleteObject(bitmap)
    gdi.DeleteDC(memory)
    user.ReleaseDC(None, screen)
    if file is None:
        return w, h, data.raw
    save(file, w, h, data.raw)


def save(file, w, h, data):
    raw = bytearray(w * h * 3)
    raw[0::3], raw[1::3], raw[2::3] = data[2::4], data[1::4], data[0::4]
    rows = b"".join(b"\0" + raw[i * w * 3:(i + 1) * w * 3] for i in range(h))
    part = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    file.write_bytes(b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows, 6)) + part(b"IEND", b""))


def click(handle, x, y):
    left, top = place(handle)
    user.SetCursorPos(left + x, top + y)
    time.sleep(0.3)
    user.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.05)
    user.mouse_event(4, 0, 0, 0, 0)


def until(done, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = done()
        if found:
            return found
        time.sleep(0.25)
    return None


def motion(on):
    was = wintypes.BOOL()
    user.SystemParametersInfoW(0x1042, 0, ctypes.byref(was), 0)
    done = user.SystemParametersInfoW(0x1043, 0, ctypes.c_void_p(1 if on else 0), 3)
    now = wintypes.BOOL()
    user.SystemParametersInfoW(0x1042, 0, ctypes.byref(now), 0)
    print("animations of the system: was", was.value, "asked", on, "done", done, "now", now.value, flush=True)


failed = 0
print("start", end=" "); motion(True)
for theme, moves in (("day", True), ("night", change == "after")):
    motion(moves)
    with tempfile.TemporaryDirectory(prefix="qr-", ignore_cleanup_errors=True) as folder:
        folder = Path(folder)
        (folder / "sample").mkdir()
        env = os.environ | {"SWIFT_BACKTRACE": "enable=no", "HOME": str(folder), "XDG_CONFIG_HOME": str(folder), "XDG_DATA_HOME": str(folder), "XDG_CACHE_HOME": str(folder), "TG_QR_LINK": "https://t.me/telegram", "TG_QR_DELAY": "20"}
        said = out / f"{theme}.log"
        with said.open("wb") as log:
            child = subprocess.Popen([str(app), "--root", str(folder / "root"), "--sample", str(folder / "sample"), "--open", "settings.root", f"--{theme}", "--size", f"{WIDTH}x{HEIGHT}"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env)
            try:
                found = until(lambda: window(child.pid), 60)
                print(theme, "window", found, "alive", child.poll(), flush=True)
                if not found:
                    failed += 1
                    continue
                handle, width, height = found
                size = (min(width, 1000), min(height, 700))
                user.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0001 | 0x0004)
                user.SetForegroundWindow(handle)
                time.sleep(15)
                scale = width / WIDTH
                picture(handle, out / f"{theme}-settings.png", size)
                click(handle, int(325 * scale), int(65 * scale))
                shown = until(lambda: b"QrFixture: shown" in said.read_bytes(), 40)
                time.sleep(9)
                picture(handle, out / f"{theme}-studio.png", size)
                if change == "pill":
                    y = int((40 + 260.5 + 150 + 28) * scale)
                    click(handle, int(500 * scale), y)
                    begun = time.monotonic()
                    for i in range(24):
                        at = int((time.monotonic() - begun) * 1000)
                        picture(handle, out / f"{theme}-sweep-{i:02}-{at:05}.png", size)
                    time.sleep(1)
                    picture(handle, out / f"{theme}-burning.png", size)
                    click(handle, int(500 * scale), y)
                    time.sleep(3)
                    picture(handle, out / f"{theme}-menu.png", size)
                if change == "after":
                    limit = time.monotonic() + 40
                    while b"QrFixture: change" not in said.read_bytes() and time.monotonic() < limit:
                        time.sleep(0.005)
                    begun = time.monotonic()
                    film = []
                    while time.monotonic() - begun < 1.6 and len(film) < 90:
                        film.append((int((time.monotonic() - begun) * 1000), picture(handle, None, size)))
                        time.sleep(0.01)
                    last = None
                    for at, (w, h, data) in film:
                        if data != last:
                            save(out / f"{theme}-sweep-{at:05}.png", w, h, data)
                        last = data
                    print(theme, "film", len(film), "last at", film[-1][0], flush=True)
                changed = until(lambda: b"QrFixture: change" in said.read_bytes(), 40)
                for i in range(12):
                    picture(handle, out / f"{theme}-change-{i:02}.png", size)
                time.sleep(4)
                picture(handle, out / f"{theme}-changed.png", size)
                print(theme, "shown", shown, "changed", changed, "alive", child.poll(), flush=True)
                failed += not (shown and changed and child.poll() is None)
            finally:
                child.kill()
                child.wait()
        print("\n".join(l[:240] for l in said.read_text(errors="replace").splitlines()[-6:]))
sys.exit(1 if failed else 0)
