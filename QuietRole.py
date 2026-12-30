#!/usr/bin/python3
"""Use RoleRun.py's private sample and arguments, normally --order AB --seconds 8.
Keep the chat focused. Pair raw XDamage rectangles with actual RGB transitions.
"""
import json
import os
from pathlib import Path
import statistics
import struct
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
import RoleRun as role

cap, p, check = role.cap, role.p, role.check
hold, report = role.hold, role.report


def composer(nodes):
    button = p.toggle(nodes)
    attach = p.single(nodes, lambda r, n, b: r == "push button" and n == "Send media" and b[1] > p.H-80)
    if not button or not attach:
        return None
    x, y, w, h = attach[2]
    right = button[2][0]
    if not (0 <= x+w < right <= p.W and 0 <= y < y+h <= p.H):
        return None
    field = dict(bounds=(x+w, y, right-x-w, h), entry=None, focused=None)
    pending = [node for role, _, _, node in nodes if role == "frame"]
    while pending:
        node = pending.pop()
        if not node:
            continue
        if node.get_role_name() == "entry" and node.get_component_iface():
            b = node.get_component_iface().get_extents(p.Atspi.CoordType.WINDOW)
            if x+w <= b.x < right and y <= b.y < y+h and b.width and b.height:
                field.update(entry=(b.x, b.y, b.width, b.height),
                             focused=node.get_state_set().contains(p.Atspi.StateType.FOCUSED))
                break
        pending.extend(node.get_child_at_index(i) for i in range(node.get_child_count()))
    return field


def crop(raw, box):
    x, y, w, h = box
    return b"".join(raw[i:i+w*4] for i in range((y*p.W+x)*4, ((y+h)*p.W+x)*4, p.W*4))


def bounds(rgb, region):
    x, y0, w, h = region
    left, top, right, bottom = w, p.H, 0, 0
    for y in range(y0, y0+h):
        row = rgb[y*p.W+x:y*p.W+x+w]
        if row.count(0) < w:
            left = min(left, w-len(row.lstrip(b"\0")))
            right = max(right, len(row.rstrip(b"\0")))
            top, bottom = min(y, top), y+1
    return (x+left, top, right-left, bottom-top) if right else None


def delta(a, b, editor):
    bits = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
    rgb = (bits | (bits >> 8) | (bits >> 16)).to_bytes(len(a), "little")[::4]
    def count(box):
        return p.changed(crop(a, box), crop(b, box))
    return dict(pixels=len(rgb)-rgb.count(0), bounds=bounds(rgb, (0, 0, p.W, p.H)), field=bounds(rgb, editor),
                icon=count(role.ICON), header=count(role.HEADER), composer=count(editor))


def area(event):
    rect = getattr(event, "area", None)
    if hasattr(rect, "x"):
        return rect.x, rect.y, rect.width, rect.height
    if isinstance(rect, (tuple, list)):
        return tuple(rect)
    return struct.unpack_from("=hhHH", event._binary, 16)


def quiet(win, proc, seconds, out, result, phase, final=None):
    if phase != "rest":
        return hold(win, proc, seconds, out, result, phase, final)
    field = p.observe(proc.pid, composer, 3)
    check(field, "Missing sample composer controls")
    editor = field["bounds"]
    events, samples, pair = [], [], []
    previous = None
    until, next_event = win.until, win.d.next_event

    def event():
        e = next_event()
        if e.type == win.kind and e.damage == win.did:
            events.append((e.timestamp, area(e)))
        return e

    def wait(deadline):
        nonlocal previous
        if previous is None:
            previous = win.pixels(p.H)
        start = len(events)
        with patch.object(win.d, "next_event", event):
            n = until(deadline)
        check(n == len(events)-start, "Unmatched XDamage events")
        if n:
            current = win.pixels(p.H)
            item = delta(previous, current, editor)
            item.update(first=start, rectangles=n)
            samples.append(item)
            if item["composer"] and not pair:
                pair.extend(crop(frame, editor) for frame in (previous, current))
            if pair:
                item["state"] = next((i for i, frame in enumerate(pair)
                                      if not p.changed(frame, crop(current, editor))), None)
            previous = current
        return n

    failure = None
    try:
        with patch.object(win, "until", wait):
            hold(win, proc, seconds, out, result, phase, final)
    except RuntimeError as error:
        if phase not in result["measurements"]:
            raise
        failure = error
    field_stable = field == p.observe(proc.pid, composer, 3)
    for i, raw in enumerate(pair):
        p.picture(out/f"composer-{i}.png", raw, editor[2:])
    stamps = [s for i, (s, _) in enumerate(events) if not i or s != events[i-1][0]]
    gaps = [(b-a) & 0xffffffff for a, b in zip(stamps, stamps[1:])]
    measured = result["measurements"][phase]
    check((len(stamps), len(events)) == (measured["updates"], measured["rectangles"]),
          "Unexpected XDamage counts")
    changes = [v for v in samples if v["composer"]]
    box = changes[0]["field"] if len({v["field"] for v in changes}) == 1 else None
    times = [events[v["first"]][0] for v in changes]
    delays = [(b-a) & 0xffffffff for a, b in zip(times, times[1:])]
    one_per_sample = len(stamps) == len(samples) and all(
        events[v["first"]][0] == events[v["first"]+v["rectangles"]-1][0] for v in samples)
    blink = bool(one_per_sample and box and field_stable and field["focused"] and len(delays) >= 5
                 and 420 <= statistics.median(delays) <= 580 and 1 <= box[2] <= 3 and 8 <= box[3] <= 32
                 and abs(box[0]-field["entry"][0]) <= 4
                 and all(v["state"] == 1-i%2 for i, v in enumerate(changes)))
    proof = result["proof"]["quiet"] = dict(
        composer=field, field_stable=field_stable, updates=len(stamps), samples=len(samples), resolved=one_per_sample,
        full_window=sum(rect == (0, 0, p.W, p.H) for _, rect in events),
        changed=sum(v["pixels"] > 0 for v in samples), icon=sum(v["icon"] > 0 for v in samples),
        header=sum(v["header"] > 0 for v in samples), field_bounds=box, caret_pattern=blink,
        field_transitions=len(changes), outside=sum(v["pixels"] > v["composer"] for v in samples),
        median_gap_ms=statistics.median(gaps) if gaps else None)
    p.save(out/"quiet.json", dict(summary=proof, damage_ms_xywh=events, transitions=samples))
    if failure:
        raise failure
    check(field_stable, "Composer moved or changed focus")
    check(not proof["icon"], "Icon changed between rest samples")


def summary(out, info):
    report(out, info)
    with (out/"summary.md").open("a") as stream:
        print("\nFocused chat at rest. RGB changes per 200 ms interval with XDamage. "
              "See quiet.json for raw rectangles and per-region counts.", file=stream)
        for trial in info["runs"]:
            q = trial["proof"].get("quiet")
            if q:
                print(f"- {trial['run']} had {q['updates']} updates, {q['full_window']} full-window "
                      f"rectangles and {q['changed']} RGB transitions. Header {q['header']}, icon {q['icon']}. "
                      f"Composer {q['field_transitions']} at xywh {q['field_bounds']}, "
                      f"elsewhere {q['outside']}, median gap {q['median_gap_ms']} ms. "
                      f"One sample per update {q['resolved']}. Caret pattern {q['caret_pattern']}.", file=stream)


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    cap.offline()
    cap.SCRIPT = Path(__file__).resolve()
    role.hold, role.report = quiet, summary
    if sys.argv[1:2] == ["--one"]:
        role.one(json.loads(sys.argv[2]))
    else:
        role.run()
