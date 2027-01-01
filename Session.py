#!/usr/bin/python3
"""Record only the off-line sample window on the Xvfb host, never a desktop."""
import argparse
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import select
import signal
import statistics
import subprocess as sp
import sys
import tempfile
import time

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve()
PEER = 8597704992
SIZE = (1000, 860)
TOOLS = {  # git blobs in tools/stress-chat at d0659e225
    "fixtures.py": "3a55e1e8f2e6459093577bf83c17a06c99c2feab",
    "launcher.py": "4a4aeaf396ba7bb4a3e525897a84e7f212c63c35",
    "history.json": "0a32411d3550b8ed1404716de863f10a34fc5677",
    "content.json": "53892536222f1131a8bea318ab6ccdbad08a4086",
}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def offline(pid="self"):
    p = Path("/proc") / str(pid)
    interfaces = [s.split(":", 1)[0].strip() for s in (p / "net/dev").read_text().splitlines()[2:]]
    check(interfaces == ["lo"] and (p / "ns/net").samefile("/proc/self/ns/net"),
          "Run under unshare --net with only loopback, before starting Xvfb")


def load_tools(source):
    folder = Path(source) / "tools/stress-chat"
    for name, blob in TOOLS.items():
        data = (folder / name).read_bytes()
        digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        check(digest == blob, "Unexpected stress-chat input " + name)
    sys.path.insert(0, str(folder))
    import launcher
    return launcher


def seed_digest(seed):
    items = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in seed.iterdir() if p.is_file()}
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def wait_until(fn, message, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise RuntimeError(message)


@contextlib.contextmanager
def process(cmd, env=None, output=sp.DEVNULL):
    child = sp.Popen(cmd, stdin=sp.DEVNULL, stdout=output, stderr=sp.STDOUT, env=env)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(5)
            except sp.TimeoutExpired:
                child.kill()
                child.wait()


def command(*args):
    return sp.run(args, capture_output=True, timeout=10, text=True).stdout.strip()


def verify(child, cmd):
    check(child.poll() is None, "Sample client exited")
    p = Path("/proc") / str(child.pid)
    offline(child.pid)
    check(p.stat().st_uid == os.getuid() and (p / "exe").samefile(cmd[0]) and
          (p / "cmdline").read_bytes() == b"".join(os.fsencode(s) + b"\0" for s in cmd),
          "Unexpected executable, arguments, or sample profile")


class Window:
    def __init__(self, pid):
        from Xlib import X, display
        self.x, self.pid = X, str(pid)

        def find():
            for wid in command("xdotool", "search", "--onlyvisible", "--pid", self.pid).split():
                if (command("xdotool", "getwindowpid", wid) == self.pid and
                        command("xdotool", "getwindowname", wid)):
                    return wid

        self.wid = wait_until(find, "No private Telegram window", 30)
        command("xdotool", "windowactivate", "--sync", self.wid)
        self.d = display.Display()
        self.win = self.d.create_resource_object("window", int(self.wid))
        self.win.change_attributes(event_mask=X.VisibilityChangeMask | X.FocusChangeMask | X.StructureNotifyMask)
        self.d.sync()
        g = self.win.get_geometry()
        if (g.width, g.height) != SIZE:
            command("xdotool", "windowsize", self.wid, *map(str, SIZE))
            wait_until(self.sized, "Could not set 1000x860 client area")
        check(g.depth in (24, 32) and self.d.display.info.image_byte_order == X.LSBFirst,
              "Unexpected Xvfb pixel format")

    def sized(self):
        g = self.win.get_geometry()
        return (g.width, g.height) == SIZE

    def pixels(self, height):
        check(self.sized() and self.win.get_attributes().map_state == self.x.IsViewable, "Lost sample window")
        shot = self.win.get_image(0, 0, SIZE[0], height, self.x.ZPixmap, 0xffffffff)
        check(shot and len(shot.data)==SIZE[0]*height*4, "Unexpected X11 pixels")
        return shot.data

    def snapshot(self, path):
        from PIL import Image
        check(command("xdotool", "getwindowpid", self.wid) == self.pid, "Unexpected X11 owner")
        Image.frombytes("RGB", SIZE, self.pixels(SIZE[1]), "raw", "BGRX").save(path)

def run_one(home, spec):
    env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=str(home), XDG_SESSION_TYPE="x11",
               XDG_RUNTIME_DIR=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
               DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + str(home / "no-system-bus"))
    cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
           "dbus-run-session", "--", sys.executable, "-Bu", SCRIPT, "--one", json.dumps(spec)]
    child = sp.Popen(cmd, cwd=home, env=env, start_new_session=True)
    try:
        rc = child.wait(570)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        raise
    check(rc == 0, f"Isolated probe failed, exit status {rc}")
    return json.loads((home / "sample.json").read_text())



def enable():
    global Atspi, GLib
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    def call(method, args):
        return bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties",
                             method, args, None, 0, 5000, None)
    for prop, value in (("ScreenReaderEnabled", False), ("IsEnabled", True)):
        call("Set", GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))))
    check(call("Get", GLib.Variant("(ss)", ("org.a11y.Status", "IsEnabled"))).unpack()[0],
          "AT-SPI bus disabled")
    Atspi.init()


