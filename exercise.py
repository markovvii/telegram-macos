from pathlib import Path
import tempfile,time,subprocess as sp,os,uuid
exe=Path("check.exe").absolute()
with tempfile.TemporaryDirectory() as d:
    key=uuid.uuid4().hex
    root=Path(d)/key
    core=root/"core"
    core.mkdir(parents=True)
    env=dict(os.environ,LOOM_TIMES_RUN=key,LOOM_TIMES_ZERO=str(int(time.time()*1000)-36*3600000),LOOM_TIMES_DIRECTORY=str(root))
    def run(e):sp.run([exe],env=e,check=True,timeout=60)
    run(env)
    assert not list(core.iterdir())
    (root/"permit").write_bytes(b"")
    run(dict(env,LOOM_TIMES_RUN="5"*32))
    assert not list(core.iterdir())
    run(dict(env,LOOM_TEST_PAUSE=str(root)))
    def read():
        return [list(map(int,l.split())) for p in sorted(core.glob("*.rows"),key=lambda p:int(p.stem)) for l in p.read_text().splitlines()]
    events=read()
    assert events and all(r[0]>=35*3600000000 and len(r)==4 for r in events)
    assert all(r[0]<=s[0] for r,s in zip(events,events[1:]))
    assert [r[1:] for r in events if r[1]<40]==[[1,0,0],[3,1,0],[5,3,0],[17,1,0],[17,0,0]]
    assert [r[2] for r in events if r[1]==241]==[1]
    assert [r[1] for r in events if 57<=r[1]<=59]==[58,59]
    assert [r[3] for r in events if r[1]==40]==list(range(1,19201))
    assert sorted(r[3] for r in events if r[1]==41)==list(range(1,19201))
    assert not list(core.glob("*.part"))
    run(env)
    assert events==read()
    print("36h offset, 38400 paired concurrent events, invalid inputs, loss, pause/resume, timer and reuse OK")
