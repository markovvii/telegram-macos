"""Use the windowmenu.py arguments in a new Xvfb session and fresh output directory."""
from datetime import datetime
from pathlib import Path
import re
import subprocess as sp
import tempfile
import time

import windowmenu as ui


def stamp():
    return datetime.now().strftime("%H:%M:%S.%f")


def exercise(proc):
    ui.navigate(proc)
    intervals = {}
    # Separate observations of the two Reply items with the header menu.
    for key, msg, title in [("emoji", ui.EMOJI, "Reply"), ("header", None, "Edit"), ("text", ui.ALICE, "Reply")]:
        if key == "text" and ui.build == "before":
            ui.check_rows(proc, "orca-text-absent")
            ui.record("unavailable", action=ui.OPEN, rows=[msg.key], invoked=False)
            break
        ui.open_menu(proc, msg)
        start = stamp()
        ui.keys(proc, "Down")
        time.sleep(1.35)
        ns = ui.scan(proc)
        end = stamp()
        focused = [n["name"] for n in ns if n["role"] == "menu item" and n["focus"]]
        intervals[key] = (title, start, end)
        ui.record("Down", case=key, expected=title, menuFocus=focused, items=ui.menu(ns), interval=[start, end])
        if len(ui.named(ns, "menu item", title)) != 1 or (focused and focused != [title]):
            raise RuntimeError(f"unexpected menu focus for {key}")
        if key == "text":
            ui.menu_item(proc, title)
            ui.confirm_reply(proc, None, ui.ALICE, "orca-menu")
        else:
            ui.close_menu(proc)
    return intervals


def verify(lines, intervals):
    # Require focus AND speech on the same item after Down, in the same window of time.
    def inside(t, first, last):
        return first <= t <= last if first <= last else t >= first or t <= last

    pending = None
    heard = {}
    transitions = speech = 0
    for line in lines:
        when = line[:15]
        if "FOCUS MANAGER: Changing locus of focus from" in line:
            transitions += 1
            pending = None
            hit = re.search(r" to \[menu item: '([^']+)'\]", line)
            if hit:
                for key, (title, start, end) in intervals.items():
                    if hit[1] == title and inside(when, start, end):
                        pending = key
                        ui.record("orca-focus", time=when, case=key, name=title)
        if "SPEECH OUTPUT: '" not in line:
            continue
        speech += 1
        if pending is None:
            continue
        title, start, end = intervals[pending]
        text = line.split("SPEECH OUTPUT: '", 1)[1].split("'", 1)[0]
        if inside(when, start, end) and re.search(r"\b" + re.escape(title) + r"\b", text, re.I):
            ui.record("orca-speech", time=when, case=pending, text=text[:80])
            heard[pending] = title
            pending = None
    ui.record("announced-menu-items", items=list(heard.values()), byRow=heard,
              focusTransitions=transitions, speechLines=speech)
    required = {"header": "Edit", "emoji": "Reply"}
    if ui.build == "after":
        required["text"] = "Reply"
    if heard != required:
        raise RuntimeError(f"Orca announcement mismatch: expected {required}, heard {heard}")


def main():
    ui.configure()
    with ui.desktop(orca=True), tempfile.TemporaryDirectory() as h:
        base = Path(h)
        log = base / "orca-debug"
        reader = sp.Popen(["/usr/bin/orca", "--disable=speech,sound,braille", "--debug-file", str(log)],
                          cwd=base, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        try:
            ui.wait(lambda: log.exists() and log.stat().st_size, "Orca failed to start", 15)
            ui.record("orca-start", pid=reader.pid, version=ui.run("dpkg-query", "-W", "orca"))
            with ui.client(base, "sample") as (proc, _):
                intervals = exercise(proc)
                if reader.poll() is not None or proc.poll() is not None:
                    raise RuntimeError("reader or sample exited")
        finally:
            reader.terminate()
            reader.wait(12)
        with log.open(errors="replace") as stream:
            verify(stream, intervals)
        ui.record("success", build=ui.build)


if __name__ == "__main__":
    main()
