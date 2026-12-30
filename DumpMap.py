from pathlib import Path
import tempfile,subprocess as sp,sys,struct,os
assert sys.platform=="win32" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
csc=Path(os.environ["WINDIR"])/"Microsoft.NET"/"Framework64"/"v4.0.30319"/"csc.exe"
with tempfile.TemporaryDirectory() as d:
    p=Path(d)
    (p/"SessionNotice.h").write_text("#pragma once\nint SessionWatchStart(void);\n")
    (p/"SessionNotice.c").write_text("#include <windows.h>\n#include <stdint.h>\n#include \"SessionNotice.h\"\n\n// An opt-in last-chance notification to the launcher of this process only.\n// Keep heap, Swift runtime, path resolution and file I/O off the faulting thread.\nstatic HANDLE reportReady, finished;\nstatic volatile uint64_t *mailbox;\nstatic volatile LONG entered;\nstatic LPTOP_LEVEL_EXCEPTION_FILTER previous;\n\nstatic LONG WINAPI LastChance(EXCEPTION_POINTERS *xp) {\n    if (xp && xp->ExceptionRecord && InterlockedCompareExchange(&entered, 1, 0) == 0) {\n        LARGE_INTEGER qpc;\n        QueryPerformanceCounter(&qpc);\n        mailbox[1] = GetCurrentThreadId();\n        mailbox[2] = xp->ExceptionRecord->ExceptionCode;\n        mailbox[3] = (uint64_t)(uintptr_t)xp->ExceptionRecord->ExceptionAddress;\n        mailbox[4] = (uint64_t)(uintptr_t)xp;\n        mailbox[5] = (uint64_t)qpc.QuadPart;\n        if (SetEvent(reportReady)) WaitForSingleObject(finished, 3800);\n    }\n    if (previous && previous != LastChance) return previous(xp);\n    return EXCEPTION_CONTINUE_SEARCH;\n}\n\nint SessionWatchStart(void) {\n    wchar_t name[64] = L\"Local\\\\LoomTrace-\";\n    const DWORD start = 16;\n    if (mailbox || GetEnvironmentVariableW(L\"LOOM_TIMES_RUN\", name + start, 33) != 32) return 0;\n    for (DWORD i = start; i < start + 32; ++i) {\n        wchar_t c = name[i];\n        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return 0;\n    }\n    name[start+32] = L'M';\n    HANDLE map = OpenFileMappingW(FILE_MAP_WRITE, FALSE, name);\n    if (!map) return 0;\n    volatile uint64_t *view = (volatile uint64_t *)MapViewOfFile(map, FILE_MAP_WRITE, 0, 0, 64);\n    CloseHandle(map);\n    if (!view) return 0;\n    name[start+32] = L'R';\n    reportReady = OpenEventW(EVENT_MODIFY_STATE, FALSE, name);\n    name[start+32] = L'D';\n    finished = OpenEventW(SYNCHRONIZE, FALSE, name);\n    if (!reportReady || !finished) {\n        if (reportReady) CloseHandle(reportReady);\n        if (finished) CloseHandle(finished);\n        UnmapViewOfFile((const void *)view);\n        return 0;\n    }\n    mailbox = view;\n    previous = SetUnhandledExceptionFilter(LastChance);\n    mailbox[0] = GetCurrentProcessId();\n    return 1;\n}\n")
    (p/"test.c").write_text("#include <windows.h>\n#include \"SessionNotice.h\"\nstatic volatile char dummy[2000];\nint main(void) {\n    SetErrorMode(SEM_NOGPFAULTERRORBOX | SEM_FAILCRITICALERRORS);\n    if(!SessionWatchStart()) return 6;\n    for(int k=0;k<2000;++k) dummy[k]=(char)(k%79+33);\n    HMODULE a=LoadLibraryW(L\"version.dll\"); if(a)FreeLibrary(a);\n    Sleep(3900);\n    RaiseException(0xE0714210, EXCEPTION_NONCONTINUABLE,0,NULL);\n    return 7;\n}")
    sp.run(["clang","-O2","-Wall","-Werror","SessionNotice.c","test.c","-o","Probe.exe"],cwd=p,check=True)
    sp.run([csc,"/nologo","/optimize+","/codepage:65001","/platform:x64","/out:"+str(p/"Try.exe"),"CrashNote.cs","TrialMap.cs"],check=True)
    r=sp.run([p/"Try.exe"],cwd=p,timeout=32)
    assert r.returncode==0,r.returncode
    found=list(p.rglob("*.dmp"))
    assert len(found)==4
    for dump in found:
        body=dump.read_bytes()
        assert len(body)<8388608 and body[:4]==b'MDMP'
        count,offset=struct.unpack_from("<II",body,8)
        flags=struct.unpack_from("<Q",body,24)[0]
        streams={t:(n,o) for t,n,o in [struct.unpack_from("<III",body,offset+12*i) for i in range(count)]}
        assert flags&0x1ca8==0x1ca8 and flags&2==0 and 9 not in streams
        assert bytes(i%79+33 for i in range(2000)) not in body
        assert 3 in streams and 4 in streams
        print("Synthetic filtered file",len(body),hex(flags),sorted(streams.keys()))
        assert 16 in streams and 17 in streams
        s,entry,n=struct.unpack_from("<IIQ",body,streams[16][1])
        q,k,nt=struct.unpack_from("<III",body,streams[17][1])
        unloaded=struct.unpack_from("<III",body,streams[14][1])[2] if 14 in streams else None
        print("VM and threads",s,entry,n,q,k,nt,"unloaded",unloaded)
        assert s>=16 and entry>=48 and n>30 and nt>0 and s+entry*n<=streams[16][0] and q+k*nt<=streams[17][0]
        if dump.name.startswith("Crash"):
            assert 6 in streams
            assert struct.unpack_from("<I",body,streams[6][1]+8)[0]==0xE0714210
        else: assert 6 not in streams
    assert not list(p.rglob("*.work"))
print("Crash notice, real minidump streams, two hang samples, cooldown and cleanup pass")
