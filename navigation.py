import contextlib
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import subprocess as sp
import sys
import tempfile
import time

import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib
def record(event, **details):
    line = json.dumps(dict(at=time.time_ns() // 1000, event=event, **details), ensure_ascii=False)
    with (out / "events.jsonl").open("a", encoding="utf-8") as f:
        print(line, file=f)
    print(line[:620], flush=True)


def run(*cmd, optional=False):
    p = sp.run(cmd, capture_output=True, text=True, timeout=10)
    if p.returncode and not optional:
        raise RuntimeError((cmd, p.stderr[:200]))
    return p.stdout.strip()


def wait(read, reason, timeout=8):
    # Poll reads only. An action or keystroke must never be retried on a replaced tree.
    deadline = time.monotonic() + timeout
    error = None
    while time.monotonic() < deadline:
        for _ in range(48):
            if not GLib.MainContext.default().iteration(False):
                break
        try:
            answer = read()
            if answer:
                return answer
        except GLib.Error as exc:
            error = exc
        time.sleep(.09)
    raise RuntimeError(reason) from error

def find_window(proc):
    if proc.poll() is not None:
        raise RuntimeError(f"sample exited with {proc.returncode}")
    for w in run("xdotool", "search", "--onlyvisible", "--name", "^Telegram", optional=True).split():
        if run("xdotool", "getwindowpid", w, optional=True) == str(proc.pid):
            return w


def keys(proc, *names):
    w = run("xdotool", "getactivewindow")
    if proc.poll() is not None or run("xdotool", "getwindowpid", w, optional=True) != str(proc.pid):
        raise RuntimeError("focus left the sample process")
    run("xdotool", "key", "--delay", "80", *names)


def snapshot(proc):
    if proc.poll() is not None:
        raise RuntimeError(f"Telegram exited with {proc.returncode}")
    nodes = []

    def visit(n, parent):
        role = n.get_role_name()
        component = n.get_component_iface()
        box = None
        if component:
            b = component.get_extents(Atspi.CoordType.WINDOW)
            box = [b.x, b.y, b.width, b.height]
        a = n.get_action_iface()
        names = [Atspi.Action.get_action_name(a, j) for j in range(Atspi.Action.get_n_actions(a))] if a else []
        text = n.get_text_iface() if role in ("entry", "text", "search box") else None
        value = Atspi.Text.get_text(text, 0, Atspi.Text.get_character_count(text))[:160] if text else None
        states = n.get_state_set()
        index = len(nodes)
        nodes.append(dict(name=(n.get_name() or "")[:192], role=role, parent=parent, box=box, actions=names,
                          focus=states.contains(Atspi.StateType.FOCUSED), checked=states.contains(Atspi.StateType.CHECKED),
                          value=value, _node=n))
        for j in range(n.get_child_count()):
            child = n.get_child_at_index(j)
            if child:
                visit(child, index)

    root = Atspi.get_desktop(0)
    for i in range(root.get_child_count()):
        app = root.get_child_at_index(i)
        if app and app.get_process_id() == proc.pid:
            app.clear_cache()
            visit(app, None)
            break
    return nodes


def scan(proc, predicate=bool, reason="empty accessibility tree", timeout=8):
    def read():
        nodes = snapshot(proc)
        if nodes and predicate(nodes):
            return nodes
    return wait(read, reason, timeout)


def capture(proc, w, label):
    ns = scan(proc)
    public = [{k: v for k, v in n.items() if k != "_node"} for n in ns]
    (out / (label + ".json")).write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
    run("import", "-silent", "-window", w, str(out / (label + "-main.png")))
    record("capture", label=label, frames=[n["name"] for n in ns if n["role"] == "frame"])
    return ns


def press(nodes, description):
    if len(nodes) != 1 or nodes[0]["actions"] != ["click"]:
        raise RuntimeError(f"expected a single clickable {description}, found {len(nodes)}")
    ok = Atspi.Action.do_action(nodes[0]["_node"].get_action_iface(), 0)
    record("press", target=description, actions=nodes[0]["actions"], ok=ok)
    if not ok:
        raise RuntimeError("AT-SPI rejected " + description)



def enable():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    for prop, value in [("ScreenReaderEnabled",False),("IsEnabled", True)]:
        bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                      GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", value))), None, 0, 5000, None)
    Atspi.init()

class App:
    def __init__(self):
        self.pid=int(os.environ["APP_PID"])
        self.proc=Path("/proc")/str(self.pid)
        self.initial=self.read()[0]

    def poll(self):
        try:
            if self.read()[0]==self.initial: return None
        except (OSError,ValueError,IndexError):
            pass
        return -1

    def read(self):
        fields=(self.proc/"stat").read_text().rsplit(")",1)[1].split()
        return int(fields[19]),int(fields[11])+int(fields[12]),int(fields[21])*os.sysconf("SC_PAGE_SIZE")

def shown():
    return run("xdotool", "getwindowpid", run("xdotool", "getactivewindow"), optional=True)==str(proc.pid)

def row(ns):
    return [n for n in ns if n["role"]=="push button" and n["name"].startswith("Stress Lab,")
            and n["box"] and min(n["box"][2:])>0 and n["actions"]==["click"]]

def status(ns):
    relevant=[(n["role"],n["name"][:62]) for n in ns if "Stress Lab" in n["name"] or "Saved Messages" in n["name"]]
    return dict(matches=relevant[:12], panels=sum(n["role"]=="panel" and len(n["actions"])>0 for n in ns),
                headers=[n["name"][:32] for n in ns if n["role"]=="heading"][:6],names=len(ns))


import collections
from PIL import Image,ImageChops
HZ=os.sysconf("SC_CLK_TCK")
def stats(path):
    head, fields = path.read_text().rsplit(")", 1)
    fields = fields.split()
    return head.split("(", 1)[1], int(fields[19]), int(fields[11]), int(fields[12])


def memory(root):
    values = {}
    for file in ("status", "smaps_rollup"):
        try:
            for line in (root / file).read_text().splitlines():
                name, _, raw = line.partition(":")
                if name in {"VmRSS", "VmHWM", "RssAnon", "VmSwap", "Pss", "Private_Clean", "Private_Dirty"}:
                    values[name] = int(raw.split()[0])
        except (FileNotFoundError, PermissionError):
            if file == "status": raise
    return values


def stat_snapshot(root):
    threads = {}
    for task in (root / "task").iterdir():
        try:
            name, born, user, kernel = stats(task / "stat")
            threads[int(task.name), born] = (name, user, kernel)
        except (FileNotFoundError, ProcessLookupError):
            pass
    _, _, usr, sys_ticks = stats(root / "stat")
    return time.monotonic(), time.time_ns() // 1000, usr + sys_ticks, threads


def measure(proc, phase, seconds=11):
    root = Path("/proc") / str(proc.pid)
    before = memory(root)
    a = prev = stat_snapshot(root)
    by_thread = collections.Counter()
    bins = []
    for second in range(1, seconds + 1):
        time.sleep(max(0, a[0] + second - time.monotonic()))
        if proc.poll() is not None: raise RuntimeError("application exited during " + phase)
        b = stat_snapshot(root)
        elapsed = b[0] - prev[0]
        bins.append(round((b[2] - prev[2]) * 100 / HZ / elapsed, 2))
        for key, (name, usr, sys_ticks) in b[3].items():
            _, old_usr, old_sys = prev[3].get(key, ("", 0, 0))
            by_thread[key[0], name] += usr + sys_ticks - old_usr - old_sys
        prev = b
    duration = b[0] - a[0]
    scale = 100 / HZ / duration
    return dict(phase=phase, start_us=a[1], end_us=b[1], seconds=round(duration, 3),
                cpu_one_core=round((b[2] - a[2]) * scale, 2), cpu_by_second=bins,
                hot_threads=[dict(tid=tid, name=name, main=tid == proc.pid, cpu_one_core=round(n * scale, 2))
                             for (tid, name), n in by_thread.most_common(10) if n],
                threads_before=len(a[3]), threads_after=len(b[3]), before_kib=before, after_kib=memory(root))



def frame(ns, name):
    return any(n["role"]=="frame" and n["name"]==name for n in ns)

def is_list(ns):
    return frame(ns, "Telegram") and bool(row(ns)) and any(n["role"]=="entry" and n["name"]=="Search (Ctrl+K)" for n in ns) and not any(n["role"]=="entry" and n["name"]=="Write a message..." for n in ns)

def in_switcher(ns):
    return any(n["role"]=="entry" and n["name"]=="Search" for n in ns)

def search(query=None):
    keys(proc,"ctrl+k")
    scan(proc,in_switcher,"switcher did not open")
    if query:
        keys(proc,*query)
        scan(proc,lambda ns:in_switcher(ns) and any(n["role"]=="entry" and n["value"]==query for n in ns) and any(n["name"]=="Saved Messages" and n["role"]=="push button" for n in ns),"no Saved Messages result")
        time.sleep(.65)

def diff(a,b):
    with Image.open(a) as aa, Image.open(b) as bb:
        if aa.size!=bb.size:return None
        box=ImageChops.difference(aa.convert("RGB"),bb.convert("RGB")).getbbox()
        return list(box) if box is not None else []

reference=None
def sample(name,check=None,delay=3,seconds=7):
    global reference
    if check:scan(proc,check,name+" unavailable",timeout=22)
    time.sleep(delay)
    if not shown():raise RuntimeError("window changed")
    ns=capture(proc,w,name)
    a=out/(name+"-main.png")
    b=out/(name+"-end.png")
    record("page",label=name,**status(ns))
    if check and not check(ns):raise RuntimeError("unexpected page "+name)
    measure_raw=measure(proc,name,seconds=seconds)
    (out/(name+"-measure.json")).write_text(json.dumps(measure_raw,indent=2))
    run("import","-silent","-window",w,str(b))
    end=scan(proc)
    if check and not check(end):raise RuntimeError("page moved during "+name)
    if reference is None and is_list(ns):
        reference=a
    record("sample",label=name,cpu=measure_raw["cpu_by_second"],one_core=measure_raw["cpu_one_core"],
           changed=diff(a,b),list_diff=diff(reference,b) if reference and is_list(end) else None,
           row=[r["name"][:26] for r in row(ns)],frames=[r["name"] for r in end if r["role"]=="frame"])
    return end

def exit_to_list(name):
    keys(proc,"Escape")
    sample(name,is_list)

def saved(prefix):
    search("sav")
    capture(proc,w,prefix+"-result")
    keys(proc,"Return")
    sample(prefix+"-saved",lambda ns:frame(ns,"Saved Messages"),delay=2,seconds=5)
    exit_to_list(prefix+"-left-saved")

if __name__=="__main__":
    enable()
    if len(sys.argv)>1 and sys.argv[1]=="--enable":sys.exit(0)
    out=Path(os.environ["CASE_DIR"])
    proc=App()
    auto=os.environ["AUTO_OPEN"]=="1"
    w=wait(lambda:find_window(proc),"No window after switch",timeout=30)
    run("xdotool","windowactivate","--sync",w)
    run("xdotool","mousemove","0","0")
    record("case",case=os.environ["CASE"],auto=auto,seed=os.environ["SEED_SHA256"],
           geometry=run("xdotool","getwindowgeometry",w),refresh=run("xrandr","--current")[:300])
    try:
        def field_active(ns):
            return any(n["role"]=="entry" and n["name"]=="Message in General..." and n["focus"] for n in ns)

        def lab_ready(ns):
            return frame(ns,"Stress Lab") and field_active(ns) and sum(n["role"]=="panel" for n in ns)>=2

        def channel_ready(ns):
            return frame(ns,"Stress Channel") and any(n["role"]=="panel" for n in ns)

        route="auto" if auto else os.environ["ROUTE"]
        ready=channel_ready if route=="channel" else lab_ready
        if not auto:
            scan(proc,is_list,"list unavailable",timeout=30)
            time.sleep(3)
            ns=capture(proc,w,"list")
            candidates=[n for n in ns if n["role"]=="push button" and n["name"].startswith(("Stress Channel,", "Stress Lab,")) and n["box"] and min(n["box"][2:])>0]
            assert len(candidates)==2 and len(row(ns))==1 and candidates[0]["box"][1]<row(ns)[0]["box"][1]
            assert all(not n["focus"] and not n["value"] for n in ns if n["role"]=="entry")
            if route=="key":
                keys(proc,"End")
                time.sleep(1.0)
                ns=capture(proc,w,"after-end")
                if is_list(ns):
                    keys(proc,"Return")
            elif route=="click":
                press(row(ns),"Stress Lab")
            else:
                press([n for n in candidates if n["name"].startswith("Stress Channel,")],"Stress Channel")

        start=time.monotonic()
        consecutive=0
        observed=[]
        while time.monotonic()<48:
            try:
                ns=scan(proc,timeout=4)
                good=ready(ns)
                observed.append((round(time.monotonic()-start,2),[n["name"] for n in ns if n["role"]=="frame"],len(ns),good))
                consecutive=(consecutive+1 if good else 0)
                if consecutive>=2:break
            except GLib.Error:
                consecutive=0
            time.sleep(.65)
        opened=consecutive>=2
        (out/"frames.json").write_text(json.dumps(observed))
        record("open-result",route=route,opened=opened,duration=round(time.monotonic()-start,2),last=observed[-2:])
        ns=capture(proc,w,"result")
        if opened:
            sample("open",ready,delay=3,seconds=5)
            exit_to_list("list-return")
        else:
            record("not-open",route=route,**status(ns))
            if route not in ("click","key","channel"):raise RuntimeError("no open control")
    except Exception:
        run("import","-silent","-window",w,str(out/"problem.png"),optional=True)
        raise
