"""Offline paired test of two libloom_gpui.so builds with one Telegram binary.

Inside an unprivileged Linux network namespace with only lo, run
    /usr/bin/python3 -Bu ArcCycles.py SOURCE BEFORE/Telegram AFTER/Telegram PROOF
Use an empty PROOF and identical bundles except for the library beside Telegram.
Place the unmodified cycles.py and forum.py beside this file or in ../chat-idle.
For read-only analysis use ArcCycles.py --replay PROOF (also accepts cycles-result).
"""
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import struct
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve()
SUPPORT = next(d for d in (SCRIPT.parent, SCRIPT.parent.parent / "chat-idle")
               if all((d / name).is_file() for name in ("cycles.py", "forum.py")))
sys.path.insert(0, str(SUPPORT))
import cycles as c

f, check = c.f, c.check
LIB = "libloom_gpui.so"
HALF = (("before", "off"), ("after", "off"), ("after", "on"), ("before", "on"))
ORDER = (HALF + HALF[::-1]) * 2 + HALF
CPU = ("process", "main")
ZONES = ("shield", "connection", "both", "outside", "full_window")
GENERATOR = {
    "fixtures.py": ("897db251f832b75078cf2872ea37e706b92eb789",  # 7590bb54
                    "aeb5c31476682a5549c7ffcc9d545d96312269cf"),  # c74c7799
    "history.json": ("0a32411d3550b8ed1404716de863f10a34fc5677",),
    "content.json": ("53892536222f1131a8bea318ab6ccdbad08a4086",),
}


def identity(path):
    s = path.stat()
    return dict(device=[os.major(s.st_dev), os.minor(s.st_dev)], inode=s.st_ino,
                size=s.st_size, mtime_ns=s.st_mtime_ns, ctime_ns=s.st_ctime_ns)


def receipt(path):
    item = identity(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    check(identity(path) == item, "Bundle changed while hashing")
    return dict(file=item, sha256=digest.hexdigest())


def manifests(apps):
    result = {}
    for label, app in apps.items():
        check(app.name == "Telegram" and app.is_file() and os.access(app, os.X_OK), "Expected Telegram")
        result[label] = dict(Telegram=receipt(app), loom=receipt(app.with_name(LIB)))
    check(len({r["Telegram"]["sha256"] for r in result.values()}) == 1, "Telegram binaries differ")
    check(len({r["loom"]["sha256"] for r in result.values()}) == 2, "Same library in both bundles")
    return result


def segments(lines, expected):
    """Compare kernel device/inode, including symlinks. Reject a second or deleted image."""
    count = executable = 0
    for line in lines:
        fields = line.split(None, 5)
        if len(fields) != 6:
            continue
        _, perms, _, dev, inode, path = fields
        device = [int(x, 16) for x in dev.split(":")]
        same = device == expected["device"] and int(inode) == expected["inode"]
        if same or Path(path).name.startswith(LIB):
            check(same and not path.endswith(" (deleted)"), "Wrong or stale mapped libloom_gpui.so")
            count += 1
            executable += int("x" in perms)
    check(executable > 0, "Expected executable mapping of libloom_gpui.so")
    return dict(segments=count, executable=executable, device=expected["device"], inode=expected["inode"])


def mapped(bundle):
    proc = f.proc.proc
    f.proc.check_active()
    c.offline(f.proc.pid)
    check((proc / "exe").samefile(c.app) and identity(c.app) == bundle["Telegram"]["file"],
          "Unexpected executable")
    expected = bundle["loom"]["file"]
    check(identity(c.app.with_name(LIB)) == expected, "Library changed")
    return segments((proc / "maps").read_text().splitlines(), expected)


def rectangle(event):
    area = getattr(event, "area", None)
    if hasattr(area, "x"):
        return area.x, area.y, area.width, area.height
    if isinstance(area, (tuple, list)) and len(area) == 4:
        return tuple(area)
    # XDamageNotify on the native-order Xlib connection, after the timestamp.
    raw = getattr(event, "_binary", None)
    if raw is not None and len(raw) == 32:
        return struct.unpack_from("=hhHH", raw, 16)
    raise RuntimeError("Missing XDamageNotify rectangle")


class ZonedWindow(f.Window):
    """Keep forum's idle loop and timing. Exclude the initial and trailing drain."""
    def __init__(self):
        super().__init__()
        check(self.size == c.SIZE, "Unexpected Telegram window size")
        self.buckets = []
        self.current = None

    def idle_until(self, deadline):
        self.current = []
        try:
            return super().idle_until(deadline)
        finally:
            self.buckets.append(self.current)
            self.current = None

    def drain(self):
        count = 0
        while self.d.pending_events():
            e = self.d.next_event()
            check(e.type not in (self.x.FocusOut, self.x.UnmapNotify, self.x.DestroyNotify),
                  "Window lost focus or disappeared")
            if e.type == self.x.VisibilityNotify:
                check(e.state == self.x.VisibilityUnobscured, "Obscured Telegram")
            if e.type == self.x.ConfigureNotify:
                check((e.width, e.height) == self.size, "Resized Telegram")
            if self.did is not None and e.type == self.kind and e.damage == self.did:
                count += 1
                if self.current is not None:
                    self.current.append(e)
        return count


def distribution(values):
    return dict(n=len(values), mean=round(statistics.fmean(values), 4), min=min(values), max=max(values),
                sd=round(statistics.pstdev(values), 4))


def damage(buckets, seconds):
    # Intersections count both zones independently. A single whole-window
    # rectangle says nothing about which pixels actually changed.
    bins = {key: [] for key in ("raw", *ZONES)}
    for bucket in buckets:
        counts = dict.fromkeys(bins, 0)
        for x, y, w, h in bucket:
            check(w > 0 and h > 0, "Empty damage rectangle")
            def hits(box):
                l, t, r, b = box
                return x < r and y < b and x + w > l and y + h > t
            a, b = hits(c.SHIELD), hits(c.PILL)
            counts["raw"] += 1
            counts["shield"] += a
            counts["connection"] += b
            counts["both"] += a and b
            counts["outside"] += not (a or b)
            counts["full_window"] += x <= 0 and y <= 0 and x + w >= c.SIZE[0] and y + h >= c.SIZE[1]
        for name in bins:
            bins[name].append(counts[name])
    return {key: dict(bins=v, rate=round(sum(v) / seconds, 3), **distribution(v)) for key, v in bins.items()}


def instrument(label, bundle):
    measure = f.measure
    def observed(mode):
        start = mapped(bundle)
        raw = measure(mode)
        end = mapped(bundle)
        zones = damage([[rectangle(e) for e in bucket] for bucket in f.window.buckets], raw["seconds"])
        check(zones["raw"]["bins"] == raw["damage_rectangles_by_second"], "XDamage accounting mismatch")
        raw.update(build=label, loom_sha256=bundle["loom"]["sha256"], maps=[start, end], damage=zones)
        return raw
    f.Window = ZonedWindow
    f.measure = observed


def directory(index):
    label, mode = ORDER[index]
    return f"{index + 1:02d}-{label}-{mode}"


def profile(sample, label, mode, name, bundle=None):
    check(sample["phase"] == mode and sample["mock_online"] is False, "Unexpected sample configuration")
    row = c.profile(sample)
    bad = row["exclusions"]
    row.update(build=label, run=name, seed=sample["seed"])
    probes = sample["probes"][-c.STABLE_BURSTS:] + [sample["final"]]
    if len(probes) != c.STABLE_BURSTS + 1 or any(
            p["kind"] != "shield+connection" or p["page_hash"] != row["page_hash"]
            or any(region["motion"] != "moving" or region["phases"] < 4 for region in p["zones"].values())
            for p in probes):
        bad.append("both moving indicators required throughout endpoint probes")
    if mode == "on":
        pages = [sample[k]["page"] for k in ("before", "after")]
        row["tree_nodes"] = [p["nodes"] for p in pages]
        if any(p["page"] != "list" or p["sidebar"] != "list" or p["loading"] or
               p["visible_code_messages"] or not p["nodes"] for p in pages):
            bad.append("unexpected accessibility tree")
    if bundle is not None:
        loom = bundle["loom"]
        check(sample["build"] == label and sample["loom_sha256"] == loom["sha256"]
              and len(sample["maps"]) == 2 and all(m["executable"] > 0 and
                  all(m[k] == loom["file"][k] for k in ("device", "inode")) for m in sample["maps"]),
              "Mapped library does not match the run")
        zones = sample["damage"]
        check(zones["raw"]["bins"] == sample["damage_rectangles_by_second"], "Wrong raw counts")
        row["rectangles_per_second"] = {key: zones[key]["rate"] for key in ZONES}
        row["zone_sd"] = {key: zones[key]["sd"] for key in ("raw", *ZONES)}
        if any(zones[k]["min"] <= 0 for k in c.ZONES):
            bad.append("no coverage of at least one indicator during a one-second bin")
    return row


def compare(rows):
    check(tuple((r["build"], r["mode"]) for r in rows) == ORDER, "Unexpected order")
    issues = [r["run"] + " " + reason for r in rows for reason in r["exclusions"]]
    if len({(r["seed"], r["page_hash"]) for r in rows}) != 1:
        issues.append("different fixtures or pixels outside indicator and clock masks")
    cells, pairs, estimates = {}, [], {}
    for label, mode in HALF:
        group = [r for r in rows if (r["build"], r["mode"]) == (label, mode)]
        if not any(r["exclusions"] for r in group):
            cells[label + "-" + mode] = {
                **{k: distribution([r[k] for r in group]) for k in (*CPU, "raw_damage_per_second")},
                "zones": {k: distribution([r["rectangles_per_second"][k] for r in group]) for k in ZONES},
            }
    for i in range(0, len(rows), 2):
        a, b = rows[i:i + 2]
        before, after = (a, b) if a["build"] == "before" else (b, a)
        pairs.append(dict(mode=a["mode"], runs=[a["run"], b["run"]],
                          after_minus_before_cpu_points=None if issues else {
                              k: round(after[k] - before[k], 4) for k in CPU}))
    if not issues:
        for mode in c.MODE:
            group = [r for r in rows if r["mode"] == mode]
            rates = {"raw": [r["raw_damage_per_second"] for r in group],
                     **{k: [r["rectangles_per_second"][k] for r in group] for k in c.ZONES}}
            drift = [k for k, v in rates.items() if max(v) > 1.05 * min(v)]
            deltas = {k: distribution([p["after_minus_before_cpu_points"][k] for p in pairs
                                        if p["mode"] == mode]) for k in CPU}
            estimates[mode] = dict(rate_spread_over_5_percent=drift, after_minus_before_cpu_points=deltas,
                                   matched_cadence=not drift)
    matched = not issues and all(d["matched_cadence"] for d in estimates.values())
    return dict(measurements=rows, exclusions=issues, cells=cells, adjacent_pairs=pairs, modes=estimates,
                matched_cadence=matched, on_delta_minus_off_delta_cpu_points={
                    k: round(estimates["on"]["after_minus_before_cpu_points"][k]["mean"] -
                             estimates["off"]["after_minus_before_cpu_points"][k]["mean"], 4)
                    for k in CPU} if matched else None)


def read(path):
    return json.loads(path.read_text())


def analyze(root):
    if not (root / "bundles.json").exists():
        code = root / "before" / "code" if (root / "before").exists() else root / "code"
        rows = []
        for i, mode in enumerate(c.ORDER, 1):
            name = f"{mode}-{i}"
            rows.append(profile(read(code / name / "sample.json"), "legacy", mode, name))
        check(len({(r["seed"], r["page_hash"]) for r in rows}) == 1, "Legacy page mismatch")
        check(not any(r["exclusions"] for r in rows), "Legacy samples failed validation")
        return dict(legacy=True, mapped_library_and_zones_available=False, measurements=rows,
                    modes={m: {k: distribution([r[k] for r in rows if r["mode"] == m])
                               for k in (*CPU, "raw_damage_per_second")} for m in c.MODE})
    bundles = read(root / "bundles.json")
    seed = read(root / "seed.json")["canonical_sha256"]
    rows = []
    for i, (label, mode) in enumerate(ORDER):
        name = directory(i)
        sample = read(root / "code" / name / "sample.json")
        check(sample["seed"] == seed, "Unexpected fixture")
        rows.append(profile(sample, label, mode, name, bundles[label]))
    return compare(rows)


def run(work, source, apps, out):
    out.mkdir(parents=True, exist_ok=True)
    check(not any(out.iterdir()), "Expected an empty PROOF")
    bundles = manifests(apps)
    (out / "bundles.json").write_text(json.dumps(bundles, indent=2))
    tools = source / "tools/stress-chat"
    for name, allowed in GENERATOR.items():
        data = (tools / name).read_bytes()
        check(hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() in allowed,
              "Unexpected tools/stress-chat/" + name)
    sys.path.insert(0, str(tools))
    import fixtures
    seed = work / "seed"
    fixtures.prepare(seed, fixtures.history(c.count, only=["code"]))
    c.validate_seed(seed)
    for i in range(len(ORDER)):
        name = directory(i)
        print("Starting", name)
        (out / "code" / name).mkdir(parents=True)
        with tempfile.TemporaryDirectory(dir=work, prefix=name + "-") as tmp:
            home = Path(tmp)
            env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8", HOME=tmp, XDG_SESSION_TYPE="x11",
                       XDG_RUNTIME_DIR=tmp, XDG_CONFIG_HOME=str(home / ".config"),
                       XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"),
                       DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + str(home / "no-system-bus"))
            cmd = ["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
                   "dbus-run-session", "--", sys.executable, "-Bu", SCRIPT, source, apps["before"],
                   apps["after"], out, "--one", str(i), seed]
            subprocess.run(cmd, env=env, cwd=home, check=True, timeout=215)
        c.validate_seed(seed)
    check(manifests(apps) == bundles, "Bundle changed during test")
    report = analyze(out)
    (out / "arc.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k not in ("measurements", "cells")}, indent=2))
    check(not report["exclusions"], "See arc.json for excluded runs")


def main(args):
    if len(args) == 2 and args[0] == "--replay":
        print(json.dumps(analyze(Path(args[1])), indent=2))
        return
    check(len(args) == 4 or (len(args) == 7 and args[4] == "--one"), __doc__)
    check(sys.platform == "linux" and os.geteuid() != 0, "Need unprivileged Linux user")
    c.offline("self")
    os.umask(0o077)
    source, before, after, out = (Path(arg).absolute() for arg in args[:4])
    apps = dict(before=before, after=after)
    c.out = out
    if len(args) == 7:
        i, seed = int(args[5]), Path(args[6])
        check(0 <= i < len(ORDER) and Path.home().samefile(Path.cwd()) and
              Path.home().parent == seed.parent and re.fullmatch(r":\d+(?:\.\d+)?", os.getenv("DISPLAY", ""))
              and os.getenv("DBUS_SESSION_BUS_ADDRESS"), "Expected private Xvfb, home and D-Bus")
        label, mode = ORDER[i]
        c.app = apps[label]
        instrument(label, read(out / "bundles.json")[label])
        return c.one(mode, seed, out / "code" / directory(i))
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="tg-arc-") as work:
        run(Path(work), source, apps, out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
