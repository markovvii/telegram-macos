"""UIA and HWND checks for the one fresh signed-out child on the disposable runner."""
import ctypes as c
import os
import subprocess as sp
import sys
import time

from FrameEvents import _Reader, _Window


def confirmed(request, sent, previous, first, second):
    # The command happened between request and sent. The changed state was
    # first observed between the start of the last contrary poll and first.
    low = max(0, previous - sent)
    high = first - request
    return dict(request=request, sent=sent, previous=previous, first=first,
                confirmed=second, lower=round(low, 4), upper=round(high, 4),
                uncertainty=round(high-low, 4), confirmationDelay=round(second-request, 4))


def wait(now, ui, key, read, request, sent, seconds, pause):
    until = now() + seconds * 1000
    previous = request
    first = None
    while now() < until:
        start = now()
        ok = read()
        end = now()
        if ok:
            if first is not None:
                ui[key] = confirmed(request, sent, previous, first, end)
                return True
            first = end
        else:
            if ok is False:
                previous = start
            first = None
        time.sleep(pause)
    return False


def exercise(window, reader, ui, periods, now):
    def poll(invoke=False):
        if now() > 61000:
            raise TimeoutError
        if not window.active():
            raise InterruptedError
        row = reader.poll(window.hwnd, invoke, 8)
        if not window.active():
            raise InterruptedError
        ui["polls"] += 1
        if not row:
            ui["missing"] += 1
        else:
            ui["buttonSeen"] |= row["buttons"] > 0
            ui["ambiguous"] |= row["buttons"] > 1
        return row

    def form(row):
        return row["clear"] and row["form"]

    def ready(row):
        return form(row) and row["buttons"] == 1 and row["can"]

    def panel(row):
        return row["modal"]

    def observe(key, expect, request, sent, seconds=4, pause=.045):
        def read():
            row = poll()
            if not row:
                return None
            if expect(row):
                return True
            if (expect == panel and form(row)) or (expect != panel and panel(row)):
                return False
            return None

        if not wait(now, ui, key, read, request, sent, seconds, pause):
            return False
        periods[key] = [request, ui[key]["confirmed"]]
        return True

    def resize(key, check):
        size = window.size()
        target = size[0] - 89, size[1] - 31
        if min(target) < 300:
            return False
        for action, dimensions in (("Shrink", target), ("Restore", size)):
            t = now()
            if not window.resize(dimensions):
                return False
            label = key + action
            matches = lambda: window.size() != size if action == "Shrink" else window.size() == size
            if not wait(now, ui, label, matches, t, now(), 3, .025):
                return False
            time.sleep(.45)
            row = poll()
            if not row or not check(row) or not matches():
                return False
            ui[label]["exact"] = window.size() == dimensions
            periods[label] = [t, now()]
        return True

    # As in FrameEvents, allow the initial host tree to come up. The delay
    # is part of the reported upper bound, never inferred to be app work.
    time.sleep(2.2)
    ui["firstPollAt"] = now()
    ui["authReady"] = observe("form", form, 0, 0, 12, .12)
    if not ui["authReady"]:
        return
    ui["formResize"] = resize("form", form)
    if not ui["formResize"]:
        return
    start = now()
    time.sleep(1.7)
    periods["restingForm"] = [start, now()]
    t = now()
    ui["proxyReady"] = observe("button", ready, t, t, max(2, 17-t/1000), .35)
    if not ui["proxyReady"]:
        return

    for i in range(1, 4):
        tag = str(i)
        ui["attempted"] += 1
        t = now()
        row = poll(True)
        sent = now()
        if not row.get("invoked") or not ready(row):
            return
        ui["sent"] += 1
        if not observe("open" + tag, panel, t, sent):
            return
        ui["opened"] += 1
        time.sleep(.4)
        periods["open" + tag][1] = now()
        if i == 2:
            ui["panelResize"] = resize("panel", panel)
            if not ui["panelResize"]:
                return
            time.sleep(.4)
        start = now()
        time.sleep(5.5 if i == 1 else .8)
        periods["held" + tag] = [start, now()]
        if not poll().get("modal"):
            return
        ui["held"] += 1
        t = now()
        if not window.escape():
            return
        sent = now()
        ui["escapes"] += 1
        if not observe("return" + tag, ready, t, sent):
            return
        ui["returned"] += 1
        time.sleep(.5)
        periods["return" + tag][1] = now()
    row = poll()
    ui["formAtEnd"] = bool(row and ready(row))


def run(exe, base, env, trace, ui, periods):
    if (sys.platform != "win32" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.getenv("GITHUB_REPOSITORY") != "markovvii/telegram-macos"):
        raise RuntimeError("Requires the disposable Windows runner")
    folder = base / "profile"
    assert not folder.exists() and exe.name == "Telegram.exe"
    ui.update(buttonSeen=False, ambiguous=False, polls=0, missing=0, attempted=0,
              sent=0, opened=0, held=0, escapes=0, returned=0, closed=False,
              forcedStop=False, timedOut=False, lostForeground=False, failed=False)
    proc = window = reader = None

    def now():
        return trace.ms(trace.now())

    trace.zero = trace.now()
    try:
        proc = sp.Popen([str(exe), "--root", str(folder), "--day"], env=env, cwd=exe.parent,
                        stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        ui["spawnedAt"] = now()
        trace.attach(proc)
        window = _Window(proc)
        ui["firstCheckAt"] = now()
        ui["visible"] = wait(now, ui, "window", window.active, 0, 0, 15, .02)
        if ui["visible"]:
            periods["startup"] = [0, ui["window"]["confirmed"]]
            reader = _Reader(proc.pid)
            exercise(window, reader, ui, periods, now)
    except TimeoutError:
        ui["timedOut"] = True
    except InterruptedError:
        ui["lostForeground"] = True
    except (OSError, ValueError, KeyError):
        ui["failed"] = True
    finally:
        try:
            if proc is not None:
                ui["earlyExit"] = proc.poll() is not None
                if window is not None and window.owned(window.hwnd) and window.visible(window.hwnd):
                    ui["responds"] = bool(window.ping(window.hwnd, 0, 0, 0, 2, 500, c.byref(c.c_size_t())))
                    t = now()
                    window.close()
                    ui["closed"] = wait(now, ui, "closeWindow",
                                        lambda: not window.owned(window.hwnd) or not window.visible(window.hwnd),
                                        t, now(), 4, .02)
                    if ui["closed"]:
                        periods["closeWindow"] = [t, ui["closeWindow"]["confirmed"]]
        finally:
            trace.stop()
            if proc is not None:
                # The default Windows close action can leave the process in the tray.
                try:
                    proc.wait(timeout=2)
                except sp.TimeoutExpired:
                    ui["forcedStop"] = True
                    proc.terminate()
                    proc.wait(timeout=4)
                ui["cleanExit"] = proc.returncode == 0 and not ui["forcedStop"]
            if reader is not None:
                reader.close()
            ui["profileCreated"] = (folder / "telegram.folder").is_file()
            ui["elapsed"] = now()
    ui["passed"] = (ui.get("formAtEnd", False) and ui["opened"] == ui["returned"] == 3
                    and not ui["ambiguous"] and not ui["earlyExit"] and ui["profileCreated"]
                    and ui["closed"] and ui.get("responds", False))
