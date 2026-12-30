"""Time only one new synthetic Telegram process on a disposable Windows runner. No input tracking."""
from pathlib import Path
import ctypes as ct
import csv, json, os, math, statistics, subprocess as sp, sys, tempfile, time, collections, hashlib
import threading, re, zipfile, shutil
import FrameEvents as TimeRoutes
import VerifyZip as check
assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and os.environ["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
assert sys.platform=="win32" and os.environ["RUNNER_OS"]=="Windows"
temp=Path(os.environ["RUNNER_TEMP"]).resolve()
source=temp/"native"
out=temp/"measurements"
out.mkdir()
original=check.validate_inputs(source)
assert original[0].startswith("9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2 ")
raw=source/(check.NAME+".zip")
files=check.catalog(raw)
system=Path(os.environ["SystemRoot"])
restricted={k:v for k,v in os.environ.items() if k.upper() in {"USERPROFILE","APPDATA","LOCALAPPDATA","HOMEPATH","HOMEDRIVE","SYSTEMDRIVE","PROGRAMFILES","WINDIR","SYSTEMROOT","PROGRAMDATA","TEMP","TMP","OS","NUMBER_OF_PROCESSORS","COMSPEC","USERNAME","USERDOMAIN","COMPUTERNAME","PUBLIC","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER","ALLUSERSPROFILE","COMMONPROGRAMFILES"}}
restricted["PATH"]=str(system/"System32")+";"+str(system)

import re

def firewall(only_exe,action):
    shell=system/"System32/WindowsPowerShell/v1.0/powershell.exe"
    rule="Isolated-Draw-Check-"+os.environ["GITHUB_RUN_ID"]
    start = """$ErrorActionPreference='Stop'
    New-NetFirewallRule -Name $env:ROUTE_RULE -DisplayName $env:ROUTE_RULE -Program $env:ROUTE_EXE -Action Block -Direction Outbound -Profile Any |Out-Null
    if ((Get-NetFirewallRule -Name $env:ROUTE_RULE).Action -ne 'Block') {exit 1}
    """
    end = "Remove-NetFirewallRule -Name $env:ROUTE_RULE -ErrorAction SilentlyContinue"
    try:
        job=sp.run([str(shell),'-NoLogo','-NonInteractive','-NoProfile','-Command',start if action=='block' else end],
              env=dict(os.environ,ROUTE_EXE=str(only_exe),ROUTE_RULE=rule),capture_output=True,timeout=40)
        return job.returncode==0
    except (OSError,sp.TimeoutExpired):
        return False


tool=temp/'PresentMon.exe'
def qpc():
    v=ct.c_longlong()
    assert ct.windll.Kernel32.QueryPerformanceCounter(ct.byref(v))
    return v.value

def read_tool():
    p=sp.run(["gh","api","-H","Accept: application/octet-stream","repos/GameTechDev/PresentMon/releases/assets/833612850"],capture_output=True,timeout=60)
    if p.returncode!=0 or len(p.stdout)!=980320:
        p=sp.run(["curl.exe","--retry","2","-fsSL","https://github.com/GameTechDev/PresentMon/releases/download/v2.6.1/PresentMon-2.6.1-x64.exe"],capture_output=True,timeout=60)
    assert p.returncode==0 and len(p.stdout)==980320
    assert hashlib.sha256(p.stdout).hexdigest()=="809c339627136cb618b1c702a330045614d90bed42a9a4c74f0d817d8142845a"
    assert not tool.exists()
    tool.write_bytes(p.stdout)
    print("PresentMon 2.6.1, official x64 binary matched release SHA-256")

class Timing:
    def __init__(self,dir,label):
        self.dir=dir
        self.label=label
        self.file=dir/"target.csv"
        self.process=None
        self.start=qpc()
        self.cuts={}
        self.fallback={}
        self.data={}
        fq=ct.c_longlong()
        assert ct.windll.Kernel32.QueryPerformanceFrequency(ct.byref(fq))
        self.ms=1000.0/fq.value

    def tick(self,k,log=None):
        self.cuts[k]=round((qpc()-self.start)*self.ms,3)

        if log is not None and log.is_file():
            reports=log.read_bytes().splitlines()
            pending=[l for l in reports if b"pending hosted slot" in l]
            identifiers={m[1] for l in pending if (m:=re.search(rb"present item ([0-9]+):",l))}
            sessions={l.partition(b"@")[0] for l in pending}
            self.fallback[k]=[len(reports),len(pending),len(identifiers),len(sessions)]
        else:self.fallback[k]=[0]*4

    def launch(self,pid):
        self.pid=pid
        self.tick("launch")
        args=[str(tool),"--no_console_stats","--no_track_input","--no_track_gpu",
              "--v1_metrics","--qpc_time","--process_id",str(pid),"--session_name","tgTest"+str(pid),
              "--timed","34","--terminate_after_timed","--output_file",str(self.file)]
        self.process=sp.Popen(args,cwd=self.dir,env=restricted,stdin=sp.DEVNULL,stderr=sp.STDOUT,stdout=sp.PIPE)

    def finish(self):
        if self.process is None: return
        try:
            note,_=self.process.communicate(timeout=37)
        except sp.TimeoutExpired:
            self.process.terminate()
            note,_=self.process.communicate(timeout=6)
        self.data=dict(status=self.process.returncode, points=[],cuts=self.cuts,fallback=self.fallback,warnings=len(note.splitlines()),
                       denied=b"denied" in note.lower(),permission=b"permission" in note.lower())
        if self.process.returncode or not self.file.exists() or self.file.stat().st_size<650:
            print("Trace status",self.process.returncode, "diagnostics", re.sub(r"[^a-zA-Z0-9 ._:,=-]", " ",note.decode("ascii","ignore")[:460]))
        if not self.file.exists():return
        print("Rows file bytes",self.file.stat().st_size,"frequency",round(1000/self.ms))
        with self.file.open(encoding="utf-8-sig",errors="ignore") as stream:
            rows=csv.DictReader(stream)
            counts=collections.Counter()
            profiles=collections.defaultdict(list)
            for x in rows:
                if x.get("ProcessID")!=str(self.pid):continue
                try:
                    t=round((int(x["QPCTime"])-self.start)*self.ms,3)
                    dt=float(x["msBetweenPresents"])
                    wait=float(x["msInPresentAPI"])
                    delay=float(x["msUntilDisplayed"]) if x["msUntilDisplayed"] not in ("","NA") else None
                    miss=int(x["Dropped"])
                    display=float(x["msBetweenDisplayChange"]) if x.get("msBetweenDisplayChange") not in ("","NA",None) else None
                except (KeyError,ValueError):
                    self.data["bad"]=self.data.get("bad",0)+1
                    continue
                addr=x["SwapChainAddress"]
                counts[addr]+=1
                profiles[addr].append([t,dt,wait,miss,delay,display])
        print("Rows parsed",sum(counts.values()),"skip",self.data.get('bad',0))
        self.data["traces"]=sorted(counts.values(),reverse=True)
        if counts:
            chain=counts.most_common(1)[0][0]
            self.data["points"]=profiles[chain]
            assert min(p[0] for p in profiles[chain])>=-2
            assert max(p[0] for p in profiles[chain])<120000

def distribution(series):
    a=sorted(series)
    if not a:return {}
    return {"n":len(a),"median":round(statistics.median(a),2),"over50":sum(i>50 for i in a),
            "over100":sum(i>100 for i in a),"max":round(max(a),2),"p95":round(a[math.ceil(.95*len(a))-1],2)}

def summarize(trace):
    points=trace.data.get("points",[])
    sections={}
    for name,i,j in [("form","restoreDone1","open1"),("opening","open1","modal1"),("held","modal1","held1"),
                ("closing","escape1","returned1"),("resize","resize2","restoreDone2"),("maximize","maximize","maximized"),
                ("wide","maximized","escape3"),("exitMax","returned3","unmaximized")]:
        if i not in trace.cuts or j not in trace.cuts:continue
        start,stop=trace.cuts[i],trace.cuts[j]
        rows=[p for p in points if start<=p[0]<=stop]
        if len(rows)<2:continue
        samples=[p[0]-q[0] for p,q in zip(rows[1:],rows)]
        sections[name]=dict(ms=round(stop-start,2),frames=len(rows),discarded=sum(p[3] for p in rows),
                    submit=distribution(samples),inside=distribution([p[2] for p in rows]),
                    displayed=distribution([p[5] for p in rows[1:] if p[5] and not p[3]]))
    return sections

read_tool()
with tempfile.TemporaryDirectory(dir=temp,prefix='test-timing-') as name:
    folder=Path(name)
    with zipfile.ZipFile(raw) as z:z.extractall(folder)
    app=folder/check.NAME
    exe=app/"Telegram.exe"
    assert all(check.digest(app/f)==expected for f,expected in files.items())
    print('Original client',check.digest(exe),'Original library',check.digest(app/'loom_gpui.dll'))
    assert check.digest(exe)=='53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966'
    tests=[]
    assert firewall(exe,'block')
    try:
        # Alternate composition controls. No file readback or diagnostic library is used.
        for n,direct in enumerate([True,False,False,True]):
            label=("default" if direct else "hwnd")+str(n)
            d=folder/label
            d.mkdir()
            env=restricted.copy()
            if not direct:env["GPUI_DISABLE_DIRECT_COMPOSITION"]="1"
            trace=Timing(d,label)
            ui=TimeRoutes.run(exe,d,env,"auth",out,trace)
            report=dict(ui=ui,data=trace.data,sections=summarize(trace),composition=direct)
            tests.append(report)
            (out/(label+'.json')).write_text(json.dumps(report,allow_nan=False))
            print(label,ui.get("proxyReturned"),ui.get("maximized"),len(trace.data.get("points",[])),report["sections"].get("held"))
            if not trace.data.get("points"):break
    finally:
        firewall(exe,'unblock')
    assert all(r["ui"].get("proxyReturned")==3 and r["ui"].get("routeAtEnd") for r in tests)
    assert len(tests)==4 and all("held" in r["sections"] and "form" in r["sections"] for r in tests)
