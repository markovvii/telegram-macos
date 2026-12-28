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

def observe(label,seconds=6):
    from Xlib import display
    from Xlib.ext import damage
    import select
    time.sleep(2.4)
    if not shown(): raise RuntimeError("The sample lost focus")
    ns=capture(proc,w,label)
    record("page",label=label,**status(ns))
    d=display.Display()
    stats=[]
    try:
        try:
            win=d.create_resource_object("window",int(w))
            evtype=d.query_extension("DAMAGE").first_event
            did=win.damage_create(damage.DamageReportRawRectangles)
            d.sync()
        except Exception as e:
            evtype=None
            record("damage-error",message=str(e)[:165])
        time.sleep(.8)
        while d.pending_events():d.next_event()
        last=time.monotonic()
        initial=proc.read()
        start=last
        for i in range(seconds):
            until=start+i+1
            count=0
            pieces=[]
            while True:
                left=until-time.monotonic()
                if left<=0:break
                if evtype is None:time.sleep(left);break
                if not d.pending_events():select.select([d.fileno()],[],[],left)
                while d.pending_events():
                    ev=d.next_event()
                    if ev.type==evtype:
                        count+=1
                        if len(pieces)<1500 and hasattr(ev,"area"):
                            pieces.append((ev.timestamp,ev.area.x,ev.area.y,ev.area.width,ev.area.height))
            end=time.monotonic()
            current=proc.read()
            if current[0]!=initial[0]:raise RuntimeError("Not the same sample")
            stats.append(dict(elapsed=end-last,events=count if evtype is not None else None,rects=pieces,
                        cpu=(current[1]-initial[1])*100/(end-last)/os.sysconf("SC_CLK_TCK"),rss=current[2]))
            initial=current
            last=end
    finally:
        d.close()
    if not shown():raise RuntimeError("The sample lost focus")
    (out/(label+"-measure.json")).write_text(json.dumps(stats))
    run("import","-silent","-window",w,str(out/(label+"-end.png")))
    record("sample",label=label,cpu=[round(t["cpu"],1)for t in stats],
           events=[t["events"] for t in stats],rssMiB=[round(t["rss"]/1048576,1) for t in stats])
    return ns

def switch(query):
    keys(proc,"ctrl+k")
    time.sleep(.7)
    keys(proc,*query)
    time.sleep(1.3)
    keys(proc,"Return")
    time.sleep(1.0)

def open_lab():
    ns=scan(proc)
    if len(row(ns))==1:
        press(row(ns),"Stress Lab")
    else:
        switch("stress")
    time.sleep(1.4)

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
        time.sleep(2.2)
        initial=observe("initial")
        if not auto:
            keys(proc,"Escape")
            switch("sav")
            observe("quiet-before")
            open_lab()
            observe("lab")
        keys(proc,"Escape")
        observe("list-after")
        switch("sav")
        observe("quiet-after")
        open_lab()
        observe("return")
        keys(proc,"Escape")
        observe("second-exit")
    except Exception:
        run("import","-silent","-window",w,str(out/"problem.png"),optional=True)
        raise
