"""Orca is an independent observer. Activate sample actions via AT-SPI only."""
import re
from datetime import datetime
import subprocess as sp
import tempfile
import time
from pathlib import Path
import read as ui


intervals = {}


def stamp():
    return datetime.now().strftime('%H:%M:%S.%f')


def navigate(proc, window, title, start):
    ui.keys(window, 'Down')
    time.sleep(1.2)
    nodes = ui.scan(proc.pid)
    focus = [n['name'] for n in nodes if n['focus'] and n['role'].startswith('menu item')]
    intervals[title] = (start, stamp())
    ui.record('Down', expected=title, menuFocus=focus, items=ui.menu(nodes), interval=intervals[title])
    return nodes


def exercise(proc, window):
    ui.wait(lambda: any(n['name'].startswith('Message Lab,') for n in ui.scan(proc.pid)), 'no Message Lab', 12)
    ui.keys(window, 'ctrl+k')
    time.sleep(1)
    ui.keys(window, 'm', 'e', 's', 's')
    time.sleep(1.7)
    ui.keys(window, 'Return')
    ui.wait(lambda: ui.emoji_row(proc.pid), 'missing unique visible emoji', 12)
    time.sleep(1)
    assert not ui.menu(ui.scan(proc.pid))
    header = stamp()
    assert ui.press(proc.pid, 'More') and 'edit' in ui.wait_menu(proc, 8)
    navigate(proc, window, 'Edit', header)
    ui.close(proc, window)
    action = stamp()
    ui.row_action(proc, 'Open message menu')
    items = ui.wait_menu(proc, 8)
    ui.record('emoji-menu', items=items)
    if ui.build == 'before':
        intervals['Reply'] = (action, stamp())
        assert not items and not ui.menu(ui.scan(proc.pid))
        return
    assert ui.build == 'after' and 'reply' in items and 'forward' in items
    nodes = navigate(proc, window, 'Reply', action)
    assert [n['role'] for n in nodes if n['name'] == 'Reply'] == ['menu item']
    assert not ui.reply_preview(nodes) and ui.press(proc.pid, 'Reply')
    ui.wait(lambda: ui.reply_preview(ui.scan(proc.pid)), 'Reply preview does not match the emoji', 8)
    ui.record('reply-preview', target='Media Lab / 😀')
    ui.keys(window, 'Escape')
    ui.wait(lambda: not ui.reply_preview(ui.scan(proc.pid)), 'reply not cleared')


def verify(log):
    # Keep only Orca focus transitions to named menu items and speech that follows them.
    focus = None
    announced = []
    transitions = speech = 0
    with log.open(errors='replace') as stream:
        for line in stream:
            if 'FOCUS MANAGER: Changing locus of focus from' in line:
                transitions += 1
                hit = re.search(r" to \[menu item: '([^']+)'\]", line)
                focus = hit.group(1) if hit else None
                if focus:
                    ui.record('orca-focus', time=line[:15], name=focus[:40])
            if "SPEECH OUTPUT: '" in line:
                speech += 1
            if focus in intervals and "SPEECH OUTPUT: '" in line:
                start, end = intervals[focus]
                when = line[:15]
                if not (start <= when <= end if start <= end else when >= start or when <= end):
                    continue
                text = line.split("SPEECH OUTPUT: '", 1)[1].split("'", 1)[0]
                if re.search(r'\b' + re.escape(focus) + r'\b', text, re.I):
                    ui.record('orca-speech', time=line[:15], text=text[:80])
                    announced.append(focus)
                    focus = None
    ui.record('announced-menu-items', items=announced, focusTransitions=transitions, speechLines=speech)
    assert 'Edit' in announced, 'Orca did not announce the header control menu'
    assert ('Reply' in announced) == (ui.build == 'after'), 'Orca evidence missing or inconsistent'


with tempfile.TemporaryDirectory() as h:
    base = Path(h)
    log = base / 'orca-debug'
    wm = sp.Popen(['openbox', '--sm-disable'], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        for prop in ('IsEnabled', 'ScreenReaderEnabled'):
            ui.bus.call_sync('org.a11y.Bus', '/org/a11y/bus', 'org.freedesktop.DBus.Properties', 'Set',
                             ui.GLib.Variant('(ssv)', ('org.a11y.Status', prop, ui.GLib.Variant('b', True))), None, 0, -1, None)
        ui.Atspi.init()
        reader = sp.Popen(['/usr/bin/orca', '--disable=speech,sound,braille', '--debug-file', str(log)],
                          cwd=base, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        try:
            ui.wait(lambda: log.exists() and log.stat().st_size > 0, 'Orca failed to start', 15)
            assert reader.poll() is None
            ui.record('orca-start', pid=reader.pid, version=ui.run('dpkg-query', '-W', 'orca'))
            with ui.client(base, 'sample') as (proc, window):
                exercise(proc, window)
                assert reader.poll() is None and proc.poll() is None
        finally:
            reader.terminate()
            reader.wait(12)
            if log.exists():
                verify(log)
        ui.record('success', build=ui.build)
    finally:
        wm.terminate()
        wm.wait(5)
