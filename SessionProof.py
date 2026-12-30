from pathlib import Path
import tempfile,subprocess as sp,sys,struct,os,zipfile,json,hashlib,time
assert sys.platform=="win32" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
csc=Path(os.environ["WINDIR"])/"Microsoft.NET"/"Framework64"/"v4.0.30319"/"csc.exe"
def validate(z):
    assert z.testzip() is None
    assert sorted(z.namelist()) in [sorted(["start.json","columns.json","timeline.ndjson","end.json","Summary.txt"]),sorted(["start.json","columns.json","timeline.ndjson","interrupted.txt"])]
    assert not any(b"FORBIDDEN" in z.read(f) or b"BAD_LINE" in z.read(f) for f in z.namelist())
    return [json.loads(r) for r in z.read("timeline.ndjson").splitlines()]
with tempfile.TemporaryDirectory() as d:
    p=Path(d)
    (p/"SessionNotice.h").write_text("#pragma once\nint SessionWatchStart(void);\n")
    (p/"SessionNotice.c").write_text("#include <windows.h>\n#include <stdint.h>\n#include \"SessionNotice.h\"\n\n// An opt-in last-chance notification to the launcher of this process only.\n// Keep heap, Swift runtime, path resolution and file I/O off the faulting thread.\nstatic HANDLE reportReady, finished;\nstatic volatile uint64_t *mailbox;\nstatic volatile LONG entered;\nstatic LPTOP_LEVEL_EXCEPTION_FILTER previous;\n\nstatic LONG WINAPI LastChance(EXCEPTION_POINTERS *xp) {\n    if (xp && xp->ExceptionRecord && InterlockedCompareExchange(&entered, 1, 0) == 0) {\n        LARGE_INTEGER qpc;\n        QueryPerformanceCounter(&qpc);\n        mailbox[1] = GetCurrentThreadId();\n        mailbox[2] = xp->ExceptionRecord->ExceptionCode;\n        mailbox[3] = (uint64_t)(uintptr_t)xp->ExceptionRecord->ExceptionAddress;\n        mailbox[4] = (uint64_t)(uintptr_t)xp;\n        mailbox[5] = (uint64_t)qpc.QuadPart;\n        if (SetEvent(reportReady)) WaitForSingleObject(finished, 3800);\n    }\n    if (previous && previous != LastChance) return previous(xp);\n    return EXCEPTION_CONTINUE_SEARCH;\n}\n\nint SessionWatchStart(void) {\n    wchar_t name[64] = L\"Local\\\\LoomTrace-\";\n    const DWORD start = 16;\n    if (mailbox || GetEnvironmentVariableW(L\"LOOM_TIMES_RUN\", name + start, 33) != 32) return 0;\n    for (DWORD i = start; i < start + 32; ++i) {\n        wchar_t c = name[i];\n        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return 0;\n    }\n    name[start+32] = L'M';\n    HANDLE map = OpenFileMappingW(FILE_MAP_WRITE, FALSE, name);\n    if (!map) return 0;\n    volatile uint64_t *view = (volatile uint64_t *)MapViewOfFile(map, FILE_MAP_WRITE, 0, 0, 64);\n    CloseHandle(map);\n    if (!view) return 0;\n    name[start+32] = L'R';\n    reportReady = OpenEventW(EVENT_MODIFY_STATE, FALSE, name);\n    name[start+32] = L'D';\n    finished = OpenEventW(SYNCHRONIZE, FALSE, name);\n    if (!reportReady || !finished) {\n        if (reportReady) CloseHandle(reportReady);\n        if (finished) CloseHandle(finished);\n        UnmapViewOfFile((const void *)view);\n        return 0;\n    }\n    mailbox = view;\n    previous = SetUnhandledExceptionFilter(LastChance);\n    mailbox[0] = GetCurrentProcessId();\n    return 1;\n}\n")
    (p/"test.c").write_text("#define COBJMACROS\n#include <windows.h>\n#include <d3d11.h>\n#include <dxgi.h>\n#include <stdio.h>\n#include <stdint.h>\n#include \"SessionNotice.h\"\n\nstatic LONG seq=0;\nstatic void Batch(unsigned ms) {\n    wchar_t root[2028]={0}, from[2112], to[2112];\n    GetEnvironmentVariableW(L\"LOOM_TIMES_DIRECTORY\",root,2028);\n    int id=InterlockedIncrement(&seq)-1;\n    swprintf(from,2112,L\"%ls\\\\core\\\\%d.part\",root,id);\n    swprintf(to,2112,L\"%ls\\\\core\\\\%d.rows\",root,id);\n    FILE *f=NULL;\n    if(_wfopen_s(&f,from,L\"wb\")!=0)return;\n    if(!f) return;\n    if(id==0) fprintf(f,\"10 23 1 0\\n20 5 3 0\\n30 18 0 0\\n40 20 0 0\\n50 5 0 0\\n\");\n    for(int k=0;k<200;k++) fprintf(f,\"%u 31 7 0\\n\",ms*1000+k);\n    fprintf(f,\"%u 240 %u %d\\n\",ms*1000+220,ms*1000+262,id);\n    fclose(f);\n    MoveFileW(from,to);\n}\nint main(int argc,char **argv) {\n    SetErrorMode(SEM_NOGPFAULTERRORBOX | SEM_FAILCRITICALERRORS);\n    if(!SessionWatchStart())return 6;\n    int testing=argc>1 && argv[1][0]=='-';\n    unsigned seconds=argc>1 && !testing?(unsigned)atoi(argv[1]):18;\n    HWND w=CreateWindowExW(0,L\"STATIC\",L\"Synthetic test\",WS_OVERLAPPEDWINDOW|WS_VISIBLE,100,100,450,300,NULL,NULL,GetModuleHandleW(NULL),NULL);\n    if(!w) return 7;\n    ShowWindow(w,SW_SHOW);\n    SetForegroundWindow(w);\n    DXGI_SWAP_CHAIN_DESC spec={0};\n    spec.BufferDesc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;\n    spec.BufferDesc.Width=64;\n    spec.BufferDesc.Height=48;\n    spec.SampleDesc.Count=1;\n    spec.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;\n    spec.BufferCount=2;\n    spec.OutputWindow=w;\n    spec.Windowed=TRUE;\n    ID3D11Device *dev=NULL;\n    ID3D11DeviceContext *ctx=NULL;\n    IDXGISwapChain *swap=NULL;\n    HRESULT hr=D3D11CreateDeviceAndSwapChain(NULL,D3D_DRIVER_TYPE_WARP,NULL,0,NULL,0,D3D11_SDK_VERSION,&spec,&swap,&dev,NULL,&ctx);\n    if(FAILED(hr)) return 8;\n    ULONGLONG start=GetTickCount64();\n    unsigned phase=0, next=0;\n    for(;;) {\n        DWORD t=(DWORD)(GetTickCount64()-start);\n        if(t>=1000*seconds) break;\n        if(t>=next) {Batch(t);next=t+385;}\n        if(phase==0 && t>=1200) {ShowWindow(w,SW_MAXIMIZE);phase++;}\n        if(phase==1 && t>=2050) {ShowWindow(w,SW_RESTORE);phase++;}\n        if(phase==2 && t>=3000) {Sleep(9000);phase++;}\n        if(phase==3 && t>=12600) {ShowWindow(w,SW_HIDE);phase++;}\n        if(phase==4 && t>=14400) {ShowWindow(w,SW_SHOW);SetForegroundWindow(w);phase++;}\n        MSG m;\n        while(PeekMessageW(&m,NULL,0,0,PM_REMOVE)) { TranslateMessage(&m);DispatchMessageW(&m); }\n        if(IsWindowVisible(w) && FAILED(IDXGISwapChain_Present(swap,0,0)))return 9;\n        Sleep(15);\n    }\n    Batch(seconds*1000);\n    if(!testing && argc>2 && atoi(argv[2])) RaiseException(0xE0714210,EXCEPTION_NONCONTINUABLE,0,NULL);\n    return 0;\n}")
    sp.run(["clang","-O2","-Wall","-Werror","SessionNotice.c","test.c","-o","Probe.exe","-luser32","-ld3d11","-ldxgi"],cwd=p,check=True)
    spec=["System.Management","System.Windows.Forms","System.Drawing","System.IO.Compression","System.IO.Compression.FileSystem","System.Web.Extensions","System.Security"]
    native=Path("WindowsNative.cs").read_text()
    assert native.count("static long Free(string path) {")==1
    fake="static long SimulatedMiB=-1; static long Free(string path) { if(SimulatedMiB>=0)return SimulatedMiB;"
    (p/"TrialWindows.cs").write_text(native.replace("static long Free(string path) {",fake))
    crash_monitor=Path("CrashNote.cs").read_text()
    hook="int WriteFiltered(FileStream output,IntPtr frame) {"
    assert crash_monitor.count(hook)==1
    inject="""static bool simulated=false;
        int WriteFiltered(FileStream output,IntPtr frame) {
            if(!simulated && frame!=IntPtr.Zero) {
                simulated=true;
                output.WriteByte(11);
                output.SetLength(1800000); output.Position=16000;
                output.WriteByte(12);
                output.Flush();
                return unchecked((int)0x8007012B);
            }
    """
    if "--fault" in sys.argv: crash_monitor=crash_monitor.replace(hook,inject)
    (p/"TestCrashNote.cs").write_text(crash_monitor)
    sp.run([csc,"/nologo","/optimize+","/codepage:65001","/platform:x64","/out:"+str(p/"Try.exe"),*["/r:"+m+".dll" for m in spec],str(p/"TrialWindows.cs"),str(p/"TestCrashNote.cs"),*sorted(f for f in Path.cwd().glob("*.cs") if f.name not in ("Start.cs","WindowsNative.cs","CrashNote.cs"))],check=True)
    sp.run(["rustc","--edition","2024","-O","-o",str(p/"StageProbe.exe"),"StageProbe.rs"],timeout=90,check=True)
    from StarterCheck import trial_qa
    trial_qa(p)
    root=p/"Мой тест"
    reports=root/"Reports"
    result=sp.run([p/"Try.exe"],cwd=p,timeout=60)
    assert result.returncode==0
    zips=list(reports.glob("*.zip"))
    assert len(zips)==2
    for report in zips:
        with zipfile.ZipFile(report) as z:
            chunks=validate(z)
            if report.name.startswith("Recovered"):
                assert len(chunks)==2 and chunks[0]["data"]["interrupted"]
                assert chunks[1]["through"]==1 and chunks[1]["data"]["recovered"]
                assert chunks[1]["app"]==[[2000,5,3,0],[2099,240,2111,1]]
                print("Sealed pre-interruption tail recovered exactly once; malformed and partial batches excluded.")
            else: assert len(chunks)==32 and sum(len(r["data"]["presents"]) for r in chunks)==38400
    seconds=int(sys.argv[1]) if len(sys.argv)>1 else 18
    crash=sys.argv[2] if len(sys.argv)>2 else '1'
    job=sp.run([p/"Try.exe",str(seconds),crash],cwd=p,timeout=seconds+90)
    assert job.returncode==0
    result,=set(reports.glob("*.zip"))-set(zips)
    with zipfile.ZipFile(result) as z:
        chunks=validate(z)
        end=json.loads(z.read("end.json"))
        durations=[v for c in chunks for v in c["data"]["pings"]]
        states=[v for c in chunks for v in c["data"]["screens"]]
        snapshot=[v for c in chunks for v in c["data"]["dumps"]]
        print("Packets",len(chunks),"compressed",result.stat().st_size,"timing",end["stats"],"files",snapshot)
        print("Dumps",snapshot,"Failures",sorted(set(i[6] for i in durations)),"Errors",end["observerErrors"],end["archive"]["WriteErrors"],"end",end["exitCode"])
        assert len(chunks)>=seconds//6 and chunks[-1]["t"]>=seconds*1000
        assert end["archive"]["Events"]>3000 and not end["archive"]["Rejected"]
        assert end["archive"]["badge"]["SentDuringUpdate"]==1
        assert not end["observerErrors"] and not end["partial"]
        assert end['stats']['frames'] > 50 and end['trace']['truncated']==0 and end['trace']['dropped']==0
        if seconds>=2000: assert end['stats']['frames']>30000
        groups=[v for c in chunks for v in c["data"]["minuteMin"]]
        assert sum(v[2] for v in groups)==len(states)
        assert all(len(v)==13 and v[3]>=1 and v[6]>=1 and v[12]>=1 for v in groups)
        assert end["stats"]["resources"]["windows"]==len(groups)
        assert all(len(v)==30 for c in chunks for v in c["data"]["gauges"])
        assert len(states)>seconds*0.68 and len(durations)>seconds*2
        assert any(12000<t[0]<15700 and t[1]==0 for t in durations)
        assert any(t[0]>=14800 and t[1]==1 for t in durations)
        assert any(t[7]==1 for t in durations)
        assert end["stats"]["timeoutCount"]>=10
        assert [x[1] for x in snapshot]==([1,2,3] if int(crash) else [1,2]) and all(x[2]==0 for x in snapshot)
        assert end["dumps"]["noticeReady"] and end["dumps"]["crashed"]==bool(int(crash))
        assert int(end["exitCode"]) & 0xFFFFFFFF == (0xE0714210 if int(crash) else 0)
        assert len(list((root/"PrivateDumps").rglob("*.dmp")))==len(snapshot)
        if int(crash):
            target,=(root/"PrivateDumps").rglob("Crash-*.dmp")
            blob=target.read_bytes()
            assert len(blob)==snapshot[-1][4] and blob[:4]==b"MDMP"
            if "--fault" in sys.argv: assert len(blob)<1800000 and end["dumps"]["partialCopyRetries"]>=1
            n,dirs=struct.unpack_from("<II",blob,8)
            sections={t:(size,rva) for t,size,rva in [struct.unpack_from("<III",blob,dirs+i*12) for i in range(n)]}
            assert {3,4,6,16,17}.issubset(sections) and 9 not in sections
            assert struct.unpack_from("<I",blob,sections[6][1]+8)[0]==0xE0714210
            print("Crash dump checked, exception code matched, partial-copy retries",end["dumps"]["partialCopyRetries"])
        cpu=sum(v[15] for c in chunks for v in c["data"]["windows"]["details"] if v[15]>=0)
        mem=max(v[16] for c in chunks for v in c["data"]["windows"]["details"])
        print("Tracer CPU seconds",cpu/1e6,"peak MiB",mem,"frames",end["stats"]["frames"],"event count",end["archive"]["Events"],"zip",result.stat().st_size)
        print("Window state changes, system gauges, stalls, child exit, filtered dumps and archive integrity passed.")

    from MeasureSession import analyze
    timeline=analyze(result)
    print("Archive parser check",timeline["coverage_flags"],timeline["window"]["sample_issues"],timeline["window"]["counts"])
    assert not timeline["partial"] and timeline["app_heartbeat"]
    assert timeline["window"]["counts"]["probe_timeout"]==end["stats"]["timeoutCount"]
    assert timeline["app"]["states"]["5"]["updating_us"]==30
    assert timeline["app"]["outgoing_events_while_updating"][18]==1
    assert timeline["app"]["outgoing_events_while_updating"][20]==1
    assert timeline["window"]["counts"]["dump_ok"]==len(snapshot)
    assert timeline["window"]["counts"]["dxgi_calls"]==end["stats"]["frames"]
    assert timeline["window"]["recorder_cpu_us"]==cpu
    assert timeline["window"]["resources"]["recorder_mib"]==mem
    restored,=reports.glob("Recovered-*.zip")
    aborted=analyze(restored)
    assert aborted["partial"] and aborted["interrupted"] and aborted["app"]["codes"][5]==1
    print("Read the entire archive and an interrupted session with a late, sealed update. All counts match.")