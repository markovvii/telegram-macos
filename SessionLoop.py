"""Only isolated, signed-out windows on the disposable runner. No account data."""
from pathlib import Path
import os,json,shutil,hashlib,time,statistics,subprocess as sp,sys,tempfile,zipfile
import ctypes as ct
from ctypes import wintypes as wt
import Buttons
from StudyRelease import app,base,qa,folder,NAME,receipt,temp,sample,digest,cli,lib
assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and os.environ["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
assert not os.getenv("GH_TOKEN")
root=Path(os.environ["LOCALAPPDATA"])/"TelegramLoomTest"
reports=root/"Reports"
meta=json.loads((base/"summary.json").read_text())
full="long" in meta
sysdir=Path(os.environ["WINDIR"])/"System32"
def env():
    out=dict(os.environ)
    assert not any(n.lower().startswith("telegram_api_") for n in out)
    out.update(PATH=os.pathsep.join(map(str,(sysdir,sysdir.parent))))
    return out
def store():
    return set(reports.glob("Telegram-*.zip"))
def open_current(title,source):
    out={}
    with zipfile.ZipFile(source) as z:
        assert z.testzip() is None
        assert set(z.namelist())=={"columns.json","start.json","end.json","Summary.txt","timeline.ndjson"}
        files={f:z.read(f) for f in z.namelist()}
        for name,data in files.items():
            body=data.lower()
            assert all(pattern not in body for pattern in [b"users\\",b"telegramloomtest\\",b"http://",b"https://",b"pid_",b".dat\\",b"-----begin",b"tg://",b"\\device\\",b"\\appdata\\",b"app.dat",b"authorization:"])
        begin=json.loads(files["start.json"])
        end=json.loads(files["end.json"])
        schema=json.loads(files["columns.json"])
        rows=[json.loads(line) for line in files["timeline.ndjson"].splitlines()]
        assert begin["sha256"]["client"]==digest(app/cli)
        assert begin["sha256"]["gpu"]==digest(app/lib)
        assert not end["archive"]["LostPackets"]
        assert not end["archive"]["WriteErrors"] and not end["archive"]["Rejected"]
        assert [x['part'] for x in rows]==list(range(len(rows)))
        events=[e for x in rows for e in x["app"]]
        counts=end["archive"]["eventCounts"]
        assert len(counts)==256
        assert all(len(e)==4 and (e[1] in (240,241,242) or (1<=e[1]<len(schema["eventNames"]) and 0<=e[2]<=255)) for e in events)
        stats=end["stats"]
        stages=[s for x in rows for s in x["data"]["stages"]]
        dxgi=[s for x in rows for s in x["data"]["presents"]]
        details=[s for x in rows for s in x["data"]["windows"]["details"]]
        readings=[s for x in rows for s in x["data"]["gauges"]]
        flags=[s for x in rows for s in x["data"]["windows"]["windowChanges"]]
        wanted=[s[24] for s in stages if s[19] and s[24]>0]
        dg=[s[0] for s in dxgi]
        import bisect
        dg.sort()
        delays=[]
        for t in wanted:
            k=bisect.bisect_left(dg,t)
            if k<len(dg):delays.append(dg[k]-t)
        out=dict(seconds=round(end["elapsedMs"]/1000,3),status=end["exitCode"],size=source.stat().st_size,
            n=len(rows),started=counts[23],window=counts[24],auth_steps=counts[33],internal=end["archive"]["Events"],
            phases={i:n for i,n in enumerate(counts) if n},coreLoss=end["archive"]["CoreSkips"],
            dxgi=len(dxgi),dx_error=stats["presentErrors"],trace_lost=end["trace"]["dropped"],
            trace_extra=end["trace"]["truncated"],noise=end["trace"]["foreign"],top=end["native"],
            median_delta=statistics.median(delays) if delays else None,
            under_1ms=sum(t<1000 for t in delays),markers=stats["marks"],
            gaugeCount=len(readings),windowEvents=len(flags),gpu=stats["gpu"],pings=stats["pingCount"],
            slow=stats["slow"],timeouts=stats["timeoutCount"],errors=end["observerErrors"],
            core=end["archive"]["coreObserved"],faultReady=end["dumps"]["noticeReady"],
            drv=end["windows"]["display4101Ms"],cpu_seconds=sum(r[15] for r in details if r[15]>=0)/1e6,
            observer_mib=max((r[16] for r in details),default=None),runOverhead=end["archive"]["LargestBatchUs"],
            dumpCount=end["dumps"]["taken"],dumpEvents=sum(1 for x in rows for v in x["data"].get("dumps",[]) if v[1]==4 and v[2]==0),
            unmatched=end["trace"]["unpaired"],abandoned=end["trace"]["abandoned"],orphan=end["trace"]["orphan"],
            clock_span=end["archive"]["MaxDriftUs"],stageExamples=stages[:1],qpc=end["trace"]["qpcHz"],covered=not end["partial"])
        try:
            from MeasureSession import analyze
            measured=analyze(source)
            out["reader"]={
                "partial":measured["partial"],
                "flags":measured["coverage_flags"],
                "issues":measured["window"]["sample_issues"],
                "native_calls":measured["window"]["counts"].get("native_calls",0),
                "dxgi_calls":measured["window"]["counts"].get("dxgi_calls",0),
                "last_heartbeat_us":measured["app"]["last_heartbeat_us"],
                "tail_us":measured["unobserved_app_tail_us"],
                "modes":measured["window"]["paint"],
                "missed":measured["app"]["row_loss"]}
        except Exception as exc:
            out["reader"]={"exception_kind":type(exc).__name__}
        print(title,"report",json.dumps(out,separators=(',',':')),flush=True)
        assert stats["frames"]==len(dxgi) and len(stages)==end["native"]["packets"]
        assert all(0<=r[0]<=r[1] for r in stages)
        assert all(sum(r[3:10])<=r[1]-r[0]+8 for r in stages if r[2]!=7)
        assert not end["observerErrors"] and not end["trace"]["truncated"] and not stats["presentErrors"]
        assert not end["native"]["readerFailures"] and not end["native"]["malformed"] and not end["native"]["overwritten"]
    return out

def pid(path):
    script='$a=@(Get-Process -Name Telegram -ErrorAction SilentlyContinue|Where-Object { $_.Path -eq $env:QA_CLIENT }); if ($a.Count -eq 1){ $a[0].Id }'
    return int(sp.check_output(["powershell.exe","-NoProfile","-NonInteractive","-Command",script],
        env=dict(os.environ,QA_CLIENT=str(path)),timeout=15).strip() or b"0")
def sample_id(p):
    until=time.monotonic()+70
    while time.monotonic()<until:
        if p.poll() is not None: raise RuntimeError("The launcher exited early "+str(p.returncode))
        tag=pid(app/cli)
        if tag:return tag
        time.sleep(.45)
    raise RuntimeError("No matching signed-out child")
def main_window(tag):
    def size(w):
        box=wt.RECT()
        return (box.right-box.left)*(box.bottom-box.top) if Buttons.bounds(w,ct.byref(box)) else 0
    until=time.monotonic()+45
    while time.monotonic()<until:
        items=Buttons.members(tag)
        if items:
            big=max(items,key=size)
            if size(big)>=100000: return big
        time.sleep(.15)
    raise RuntimeError("No signed-out window")
def cpu_reader(child):
    from contextlib import contextmanager
    @contextmanager
    def open_child():
        lib=ct.WinDLL("kernel32",use_last_error=True)
        lib.OpenProcess.argtypes=[wt.DWORD,wt.BOOL,wt.DWORD]
        lib.OpenProcess.restype=wt.HANDLE
        lib.CloseHandle.argtypes=[wt.HANDLE]
        lib.GetProcessTimes.argtypes=[wt.HANDLE]+[ct.POINTER(ct.c_ulonglong)]*4
        handle=lib.OpenProcess(0x1000,False,child)
        assert handle
        def read():
            items=[ct.c_ulonglong() for _ in range(4)]
            assert lib.GetProcessTimes(handle,*(ct.byref(t) for t in items))
            return sum(t.value for t in items[2:])/1e7
        try:yield read
        finally:lib.CloseHandle(handle)
    return open_child()
def end_fixture(tag,window,exe):
    assert Buttons.own(window,tag) and Buttons.post(window,0x10,0,0)
    time.sleep(2.4)
    if pid(exe)==tag:
        # WM_CLOSE defaults to tray. This isolated, signed-out helper only
        # terminates its own hidden test process, exercising abrupt closure.
        assert os.environ["RUNNER_ENVIRONMENT"]=="github-hosted" and temp in exe.parents
        script=r"""$ErrorActionPreference='Stop'
$q=Get-Process -Id ([int]$env:CHILD_ID) -ErrorAction SilentlyContinue
if($q) {
 if($q.Path -ne $env:QA_CLIENT -or $q.MainWindowHandle -ne 0){throw 'Unexpected path or visible window'}
 $q.Kill()
 if(-not $q.WaitForExit(6000)){throw 'Closing the isolated trial failed'}
}"""
        sp.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",script],env=dict(os.environ,QA_CLIENT=str(exe),CHILD_ID=str(tag)),check=True,timeout=18)

def compare(mode,count,rest,wrapper=None):
    session=mode=="B"
    exe=(app if session else folder/NAME)/cli
    assert not pid(exe)
    prior=store()
    if session:
        p=sp.Popen([str(wrapper or (qa/"StartQA.exe")),"--signed-out"],cwd=temp,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        tag=sample_id(p)
    else:
        p=sp.Popen([str(exe),"--open","settings.shortcuts","--root",str(root/"shortcuts-1ab8929f")],
            cwd=exe.parent,env=env(),stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        tag=p.pid
    w=main_window(tag)
    show=Buttons.sig("ShowWindowAsync",wt.HWND,ct.c_int)
    time.sleep(4)
    with cpu_reader(tag) as total:
        t0=time.monotonic()
        low=total()
        time.sleep(4)
        idle=total()-low
        t1=time.monotonic();begin=total()
        for k in range(count):
            for flag in (3,9,6,9,3,9):
                assert Buttons.own(w,tag) and p.poll() is None
                show(w,flag)
                time.sleep(.55)
                if flag in (3,9):
                    assert Buttons.post(w,0x100,9,0x000f0001)
                    assert Buttons.post(w,0x101,9,0xc00f0001)
                    time.sleep(.15)
        time.sleep(.8)
        effort=total()-begin
        t2=time.monotonic()
        if rest>0:time.sleep(rest)
    end_fixture(tag,w,exe)
    code=p.wait(timeout=45)
    data=dict(mode=mode,idle=idle,run=effort,idleSpan=t1-t0,activeSpan=t2-t1)
    print("Workload",data,flush=True)
    if session:
        assert code==0
        report,=store()-prior
        data["observer"]=open_current("app",report)
    return data

def login():
    # A fixture-only launcher exercises the real signed-out account flow on an
    # empty profile, without the API fields or real credentials.
    import Study
    original_code=Study.code
    template=original_code()
    secret_free=('''var p = Prepare(true,null,null);
        p.Arguments = "--production --root \\""+Path.Combine(Root,"signed-out-test")+"\\" --wait 10 --shot \\""+Path.Combine(Root,"sign-in.png")+"\\"";''')
    inf=Study.replace1(template,"var p = Prepare(trial, id, hash);",secret_free)
    Study.code=lambda:inf
    table=json.loads((base/"records.json").read_text())
    wrapper=qa/"SignedOutTrial.exe"
    try:
        Study.compile_qa(wrapper,table,"0012345678")
    finally:
        Study.code=original_code
    root.mkdir(exist_ok=True)
    before=store()
    res=sp.run([wrapper,"--signed-out"],cwd=sample,timeout=155)
    assert res.returncode==0,res.returncode
    wrapper.unlink()
    assert (root/"sign-in.png").stat().st_size>10000 and (root/"signed-out-test/telegram.folder").is_file()
    report,=store()-before
    return open_current("login",report)

def validate_manual_dump():
    # Exercise the manual request on the empty, signed-out client. This fixture is
    # never part of either distribution. Only validate the file structure locally.
    import struct, Study
    path=root/"PrivateDumps"
    prior=set(path.glob("*/*.dmp"))
    wrapper=qa/"SnapshotTrial.exe"
    assert "signed-out-test" not in Study.code()
    src=Path("Session.cs").read_text("utf-8")
    src=Study.replace1(src,"long pulseAt=0;", "long pulseAt=0; bool asked=false;")
    src=Study.replace1(src,"facts.Pump();\n                    if(facts.Count>lastMarks)",
       "facts.Pump();\n                    if(t>4100 && !asked) asked=crash.Snapshot();\n                    if(facts.Count>lastMarks)")
    table=json.loads((base/"records.json").read_text())
    Study.compile_qa(wrapper,table,"0012345678",observer_source=src)
    try:
        result=compare("B",1,1,wrapper)
    finally:
        wrapper.unlink(missing_ok=True)
    found,=[p for p in set(path.glob("*/*.dmp"))-prior if p.name.startswith("Snapshot-")]
    size=found.stat().st_size
    assert 32<=size<=96*1024*1024
    with found.open("rb") as f:
        header=f.read(32)
        assert header[:4]==b"MDMP"
        flags=struct.unpack_from("<Q",header,24)[0]
        n,offset=struct.unpack_from("<II",header,8)
        assert 1<=n<=256 and offset+12*n<=size
        f.seek(offset)
        directory=[struct.unpack("<III",f.read(12)) for _ in range(n)]
        streams={k:(length,start) for k,length,start in directory if k}
        assert flags&0x1ca8==0x1ca8 and flags&2==0 and 9 not in streams
        assert {3,4,16,17}.issubset(streams)
        assert all(0<=start<=size and 0<=length<=size-start for length,start in streams.values())
        def number(kind,fieldOffset,fmt):
            length,start=streams[kind]
            assert length>=fieldOffset+struct.calcsize(fmt)
            f.seek(start+fieldOffset)
            return struct.unpack(fmt,f.read(struct.calcsize(fmt)))[0]
        counts=dict(threads=number(3,0,"<I"),modules=number(4,0,"<I"),regions=number(16,8,"<Q"),threadInfo=number(17,8,"<I"))
        assert all(v>=1 for v in counts.values()),counts
    found.unlink()
    assert result["observer"]["dumpCount"]>=1 and result["observer"]["dumpEvents"]==1
    receipt=dict(bytes=size,flags=hex(flags),streams=sorted(streams),**counts)
    print("Signed-out client manual dump validated locally, counters only",receipt,flush=True)
    return receipt

def run():
    assert not root.exists() or not (root/"app.dat").exists()
    outputs=[]
    fast=os.environ.get("CHECK_STUDY")=="1"
    output=login()
    for i,mode in enumerate("ABBA"):
        outputs.append(compare(mode,2,0))
    if full and not fast:
        outputs.append(compare("B",6,202))
    stats={m:{v:statistics.median(x[v] for x in outputs[:4] if x["mode"]==m) for v in ("idle","run")} for m in "AB"}
    proof=dict(login=output,order=outputs,medians=stats,manual=validate_manual_dump())
    (receipt/"results.json").write_text(json.dumps(proof,indent=2))
    print("Paired CPU seconds",stats,flush=True)
    cases=[x["observer"] for x in outputs if x["mode"]=="B"]
    for row in cases:
        assert row["seconds"]>14 and row["gaugeCount"]>8 and row["pings"]>40 and row["windowEvents"]>=5
        assert row["dxgi"]>8 and row["trace_lost"]==0 and row["top"]["connected"] and row["top"]["calls"]>8
        assert row["under_1ms"]>0 and row["top"]["flipFailed"]==0 and row["top"]["contention"]==0
    if full:
        assert output["status"]==0 and output["core"] and output["started"]==1 and output["faultReady"] and output["window"]==1
        assert all(x["core"] and x["faultReady"] and not x["coreLoss"] and x["window"]==1 and x["covered"] for x in cases)
        if not fast:assert cases[-1]["seconds"]>180

if __name__=="__main__":run()