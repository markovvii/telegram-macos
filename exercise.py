from pathlib import Path
import tempfile,time,sys,subprocess as sp,os,uuid
exe=Path("check.exe").absolute()
key=uuid.uuid4().hex
base=Path(tempfile.gettempdir())
stream=base/("sync-"+key+".part")
env=dict(os.environ,LOOM_TIMES_RUN=key,LOOM_TIMES_ZERO=str(int(time.time()*1000)))
assert not stream.exists()
try:
    sp.run([exe],env=env,check=True,timeout=10)
    assert not stream.exists()
    stream.touch(exist_ok=False)
    sp.run([exe],env=env,check=True,timeout=10)
    events=[list(map(int,l.split())) for l in stream.read_text().splitlines()]
    assert [r[1:] for r in events]==[[1,0],[3,1],[5,3],[17,1],[17,0]],events
    assert all(0<=r[0]<20000 for r in events)
    old=stream.read_bytes()
    sp.run([exe],env=env,check=True,timeout=10)
    assert stream.read_bytes()==old
    print("Five numeric codes, no writes without pre-created empty stream, range and file reuse checks passed")
finally:
    stream.unlink(missing_ok=True)
