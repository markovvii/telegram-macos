"""LABEL=before|after /usr/bin/python3 -Bu panelpress.py <Telegram> <fresh output dir>

Use a private Xvfb and dbus-run-session, as for rowmenu.py. PANEL_ORCA=1
selects a separate keyboard discovery run. Never send or edit a message.
"""
import contextlib
from datetime import datetime
import os
from pathlib import Path
import subprocess
import tempfile
import time

import rowmenu as ui


def composer(ns):
    fields = ui.named(ns, "entry", "Write a message...")
    if len(fields) != 1 or len(ui.named(ns, "frame", "Message Lab")) != 1:
        return None
    field, = fields
    text = field["_node"].get_text_iface()
    if not text or not field["focus"] or field["value"] != "":
        return None
    return dict(name=field["name"], focus=field["focus"], value=field["value"],
                characters=ui.Atspi.Text.get_character_count(text),
                caret=ui.Atspi.Text.get_caret_offset(text))


def at_rest(ns, original):
    return (not ui.menu(ns) and ui.row_state(ns) and composer(ns) == original
            and not ui.named(ns, "push button", "Discard")
            and not any(n["name"].startswith("Reply to ") for n in ns if n["role"] in ("label", "push button")))


def menu_shape(ns, msg):
    items = [n for n in ns if n["role"].startswith("menu item")]
    names = ui.menu(ns)
    if len(ui.named(ns, "frame", "Message Lab")) != 1 or len({n["parent"] for n in items}) != 1:
        raise RuntimeError("expected one menu in Message Lab")
    required = {"reply", "copy text", "forward", "select", "delete", "unpin" if msg == ui.BOB else "pin"}
    required.add("edit" if msg == ui.EMOJI else "report")
    other = "pin" if msg == ui.BOB else "unpin"
    if other in names or any(names.count(x) != 1 for x in required) or ("edit" in names) != (msg == ui.EMOJI):
        raise RuntimeError(f"unexpected menu for {msg.key}: {names}")
    reply = ui.named(items, "menu item", ui.REPLY)
    if len(reply) != 1 or reply[0]["actions"] != ["click"]:
        raise RuntimeError("missing a single actionable Reply")
    return names


def observe(proc, msg, original):
    start = time.monotonic()
    last_menu = None
    first_rest = None
    samples = 0
    unsettled = False

    def settled(ns):
        nonlocal last_menu, first_rest, samples, unsettled
        names = ui.menu(ns)
        if names:
            ready = names == last_menu and {"reply", "forward", "select"} <= set(names)
            last_menu = names
            return ready
        if last_menu is not None or not at_rest(ns, original):
            # Allow the tree to change during a menu opening, but never report
            # "unchanged" after an incomplete menu or a change of editor.
            if not unsettled:
                ui.record("panel-transition", target=msg.key, previous=last_menu, inputState=composer(ns))
            unsettled = True
            last_menu = None
            return False
        if unsettled:
            return False
        now = time.monotonic()
        if first_rest is None:
            first_rest = now
        samples += 1
        return samples >= 4 and now - first_rest >= 5

    ns = ui.scan(proc, settled, "no stable result after the panel click", 10)
    ui.record("panel-observation", target=msg.key, seconds=round(time.monotonic() - start, 2),
              unchangedSamples=samples, items=ui.menu(ns))
    return ns


def exercise(proc, w):
    ui.navigate(proc)
    ui.scan(proc, lambda ns: composer(ns) and ui.row_state(ns), "the composer did not gain focus")
    ns = ui.capture(proc, w, "initial")
    original = composer(ns)
    if not original or original["characters"] or not at_rest(ns, original):
        raise RuntimeError("expected a focused empty composer without a reply")
    ui.record("initial-composer", **original)
    results = {}
    for msg in ui.ROWS:
        ns = ui.scan(proc, lambda ns: at_rest(ns, original), "Message Lab not restored")
        index = ui.panel_index(ns, msg)
        target = ns[index]
        named = ui.named(ui.children(ns, index), "push button", ui.OPEN)
        ui.record("panel", target=msg.key, name=target["name"], actions=target["actions"], named=len(named))
        ui.press([target], "panel/" + msg.key)
        ns = observe(proc, msg, original)
        items = menu_shape(ns, msg) if ui.menu(ns) else []
        saved = ui.capture(proc, w, "panel-" + msg.key)
        if items:
            if menu_shape(saved, msg) != items:
                raise RuntimeError("menu changed before Reply")
            ui.menu_item(proc, ui.REPLY)
            ui.confirm_reply(proc, w, msg, "panel", "quote-" + msg.key)
        elif not at_rest(saved, original):
            raise RuntimeError("a late panel response changed Message Lab")
        ui.scan(proc, lambda ns: at_rest(ns, original), "panel left a reply or changed the composer")
        ui.record("panel-result", target=msg.key, result="confirmed-reply" if items else "unchanged",
                  items=items, composer=original)
        if named:
            control = menu_shape(ui.open_menu(proc, msg), msg)
            if items and items != control:
                raise RuntimeError(f"panel and named menus differ for {msg.key}: {items} vs {control}")
            ui.menu_item(proc, ui.REPLY)
            ui.confirm_reply(proc, w, msg, "named-control")
        else:
            control = []
            ui.row_action(proc, msg, ui.REPLY)
            ui.confirm_reply(proc, w, msg, "direct-control")
        results[msg.key] = dict(panel=items, named=control)
    ui.scan(proc, lambda ns: at_rest(ns, original), "the last control did not restore the editor")
    ui.check_rows(proc, "after-panel-controls")
    ui.record("success", build=ui.build, comparisons=results)


def discover(base):
    """Measure Tab reachability and Orca output separately from AT-SPI action dispatch."""
    log = base / "orca-debug"
    reader = subprocess.Popen(["/usr/bin/orca", "--disable=speech,sound,braille", "--debug-file", str(log)],
                              cwd=base, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    intervals = []
    try:
        ui.wait(lambda: log.exists() and log.stat().st_size, "Orca failed to start", 15)
        with ui.client(base) as (proc, w):
            ui.navigate(proc)
            for i in range(24):
                start = datetime.now().strftime("%H:%M:%S.%f")
                ui.keys(proc, "Tab")
                time.sleep(.4)
                ns = ui.scan(proc)
                focus = [n for n in ns if n["focus"]]
                found = [msg.key for msg in ui.ROWS if ui.panel_index(ns, msg) is not None
                         and any(n["parent"] == ui.panel_index(ns, msg)
                                 for n in ui.named(focus, "push button", ui.OPEN))]
                ui.record("tab", step=i + 1, focused=[[n["role"], n["name"]] for n in focus], target=found)
                if found:
                    time.sleep(1.)
                    intervals.append((start, datetime.now().strftime("%H:%M:%S.%f"), found))
                    ui.capture(proc, w, "focus-" + str(i + 1))
                    if any(key in found for key in ("alice", "bob")):
                        break
            if reader.poll() is not None or proc.poll() is not None:
                raise RuntimeError("reader or sample exited")
    finally:
        reader.terminate()
        reader.wait(12)
    heard = set()
    pending = None
    lines = 0
    with log.open(errors="replace") as stream:
        for line in stream:
            stamp = line[:15]
            if "FOCUS MANAGER: Changing locus of focus from" in line:
                pending = None
                if f" to [push button: '{ui.OPEN}']" in line:
                    pending = next(((a, b, targets) for a, b, targets in intervals if inside(stamp, a, b)), None)
            if "SPEECH OUTPUT: '" in line:
                lines += 1
                speech = line.split("SPEECH OUTPUT: '", 1)[1].split("'", 1)[0]
                if pending and inside(stamp, *pending[:2]) and ui.OPEN.casefold() in speech.casefold():
                    heard.update(pending[2])
                    ui.record("orca-command", rows=pending[2], speech=speech[:90])
                    pending = None
    ui.record("tab-discovery", build=ui.build, tabs=i + 1, focused=sorted({key for _, _, rows in intervals for key in rows}),
              heard=sorted(heard), speechLines=lines, textCommandConfirmed=bool({"alice", "bob"} & heard))


def inside(stamp, first, last):
    return first <= stamp <= last if first <= last else stamp >= first or stamp <= last


if __name__ == "__main__":
    ui.configure()
    orca = os.environ.get("PANEL_ORCA") == "1"
    with ui.desktop(orca=orca), tempfile.TemporaryDirectory() as home:
        try:
            if orca:
                discover(Path(home))
            else:
                with ui.client(Path(home)) as (proc, w):
                    try:
                        exercise(proc, w)
                    except Exception:
                        if proc.poll() is None:
                            with contextlib.suppress(Exception):
                                ui.capture(proc, w, "exception")
                        raise
        except Exception as exc:
            ui.record("failure", error=str(exc))
            raise
