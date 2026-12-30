from pathlib import Path
import tempfile,hashlib,zipfile,sys,json,subprocess as sp,os,plistlib,time
import VerifyZip

def tests():
    assert sys.platform=='win32' and os.environ['RUNNER_ENVIRONMENT']=='github-hosted'
    assert os.environ['GITHUB_REPOSITORY']=='markovvii/telegram-macos'
    temp=Path(os.environ['RUNNER_TEMP']).resolve()
    origin=temp/'native'
    client=temp/'observer'/'FrameCheck.exe'
    out=temp/'check-data'
    out.mkdir()
    assert client.exists()
    dry=sp.run([client,'--quick'],stdin=sp.DEVNULL,stdout=sp.PIPE,timeout=18)
    print("No window",dry.returncode)
    if dry.returncode!=2: print(dry.stdout.decode('utf-8','replace')[:800])
    assert dry.returncode==2 and not list(client.parent.glob("*.json"))
    original = VerifyZip.validate_inputs(origin)
    assert original[0].split()[0] == "9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2"
    source = origin / (VerifyZip.NAME + ".zip")
    hashes = VerifyZip.catalog(source)
    system = Path(os.environ["SystemRoot"])
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEPATH", "HOMEDRIVE", "SYSTEMDRIVE",
        "PROGRAMFILES", "WINDIR", "SYSTEMROOT", "PROGRAMDATA", "TEMP", "TMP", "OS",
        "NUMBER_OF_PROCESSORS", "COMSPEC", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
        "PUBLIC", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "ALLUSERSPROFILE",
        "COMMONPROGRAMFILES",
    }}
    env["PATH"] = str(system / "System32") + ";" + str(system)
    with tempfile.TemporaryDirectory(dir=temp) as name:
        base = Path(name)
        with zipfile.ZipFile(source) as bundle:
            bundle.extractall(base)
        app = base / VerifyZip.NAME
        exe = app / "Telegram.exe"
        assert all(VerifyZip.digest(app / f) == h for f, h in hashes.items())
        assert VerifyZip.digest(exe) == "53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966"
        with (app / "Info.plist").open("rb") as f:
            assert "DataFolder" not in plistlib.load(f)
        with tempfile.TemporaryDirectory(dir=temp) as home:
            viewer=sp.Popen([exe,"--day","--root",str(Path(home)/'p')],cwd=app,env=env,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            try:
                time.sleep(8)
                assert viewer.poll() is None
                for flag in ('--quick','--basic'):
                    result=sp.run([client,flag],stdin=sp.DEVNULL,stdout=sp.PIPE,timeout=80)
                    print(flag,result.returncode,result.stdout.decode('utf-8','replace')[:650])
                    assert result.returncode==0
                    names=list(client.parent.glob('Loom-*.json'))
                    assert len(names)==1
                    dest=out/(flag[2:]+'.json')
                    names[0].rename(dest)
                    r=json.loads(dest.read_bytes())
                    assert r['format']==2 and -1<=r['display4101Previous4h']<=250
                    assert r['build']=='1ab8929f' and not r['processEnded']
                    assert len(r['pings'])>18 and len(r['gauges'])>5 and any(m[1] and m[6]==0 for m in r['pings'])
                    assert len(r['pings'][0])==7 and len(r['gauges'][0])==14
                    assert r['system']['osBuild']>0 and r['system']['memoryMiB']>0
                    assert r['system']['profileDriveFreeMiB']>0
                    assert not any(term in dest.read_text().lower() for term in ('users\\',str(base).lower(),'http:', 'https:', 'pid_', 'microsoft_windows_', 'c:\\', '@'))
                    t=r['timeline']
                    print('trace', {k:v for k,v in t.items() if k!='frames'}, len(t['frames']),r['gauges'][1],len(r['pings']))
                    if flag=='--quick':
                        assert t['finished'] and t['clock']==1 and t['traceHz']==t['qpcHz']
                        assert not any(t[j] for j in ('startCode','enableCode','openCode','stopCode','parseCode','dropped','lostBuffers','bad','foreign','readerLost','truncated'))
                        assert len(t['frames'])>=3 and all(len(x)==4 and x[1]>=x[0]>=0 for x in t['frames'])
                    else:
                        assert r['basic'] and not t['frames']
                    assert viewer.poll() is None
            finally:
                if viewer.poll() is None:
                    viewer.terminate()
                    viewer.wait(timeout=8)
        assert all(VerifyZip.digest(app / f) == h for f, h in hashes.items())
    print('Passed read-only collector, unavailable client, DXGI and basic paths',VerifyZip.digest(client))

if __name__=='__main__':tests()
