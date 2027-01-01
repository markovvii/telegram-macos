"""Linux-only benchmark of two independently linked production players in a disposable package copy."""
import hashlib, json, os, platform, shutil, subprocess as sp, sys, time
from pathlib import Path
import bench_report
import trace

HERE=Path(__file__).resolve().parent
GOLDEN="2b953a3032266cc82b9c3cb6784c56c220dbbbb3ffb12e56ff1833bf153ccc81"
DRIVER="dd9df78529c43d36d37573da5b17fb225b510e7e97e0be3402b9cf2c6c6302fe"
REF="35c414faba648f5c4bf756a35d954fbc64d02af8"

def sha(p):
    with p.open("rb") as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
        return h.hexdigest()
def git(repo,*args):
    return sp.check_output(["git",*args],cwd=repo,text=True).strip()
def tree(repo,p): return git(repo,"rev-parse","HEAD:"+p)
def dump(path,value): path.write_text(json.dumps(value,indent=2,sort_keys=True)+"\n")

def execute(log,cmd,env,cwd,timeout):
    print("Running",log.name,cmd,flush=True)
    with log.open("w") as out:
        result=sp.run(cmd,env=env,cwd=cwd,stdout=out,stderr=sp.STDOUT,timeout=timeout)
    text=log.read_text(errors="replace")
    if result.returncode:
        lines=text.splitlines()
        print("\n".join([l[:600] for l in lines if "error:" in l or "Expected " in l][:20]+lines[-24:]),flush=True)
        raise RuntimeError(f"{log.name} exited with {result.returncode}")
    return text

def exports_step(path):
    # A and B have different public C exports. Check the linked executable itself.
    proc=sp.Popen(["nm","-g","--defined-only",str(path)],stdout=sp.PIPE,stderr=sp.DEVNULL)
    found=sum(l.rstrip().endswith(b" telegram_player_step") for l in proc.stdout)
    assert proc.wait()==0 and found in (0,1), (path,found)
    return found==1

def driver_and_bench(executable,env,cwd):
    text=sp.check_output(["xvfb-run","-a",executable,"--list-tests"],env=env,text=True,cwd=cwd,timeout=60)
    lines=[line.strip() for line in text.splitlines()]
    names=[]
    for suffix in ("RecordedPlayerTests/testPlayerThroughDecoderAndClock","RealPlayerPerformanceTests/testPlaybackObservations"):
        matches=[l for l in lines if l.endswith(suffix)]
        assert len(matches)==1, (executable,suffix,matches)
        names.append(matches[0])
    return names

def main():
    assert __debug__ and sys.flags.optimize==0 and platform.system()=="Linux"
    env=dict(os.environ)
    assert env["GITHUB_ACTIONS"]=="true" and env["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
    assert env["GITHUB_REF"].startswith("refs/heads/codex/qa28-player-release-")
    assert sha(HERE/"RecordedPlayerTests.swift")==DRIVER
    root=Path(env["GITHUB_WORKSPACE"])
    logs=root/"logs"
    host=root/"app"
    base=root/"original"
    native=root/"native"
    assert REF==env["ORIGINAL"]==git(base,"rev-parse","HEAD")
    assert env["SOURCE"]==git(host,"rev-parse","HEAD")!=REF
    for p in ["packages/Loom","tools/engine","submodules","core-xprojects","third-party","packages/TelegramHost/build.py"]:
        assert tree(host,p)==tree(base,p),p
    assert git(host/"packages/Loom","rev-parse","HEAD")==tree(host,"packages/Loom")==env["LOOM"]
    assert git(host/"submodules/telegram-ios","rev-parse","HEAD")==env["IOS"]
    # All shared package trees must be identical. Only these two package directories will be replaced.
    unique={"packages/MediaPlayerCore","packages/TelegramRust"}
    def other_packages(repo):
        return {l for l in git(repo,"ls-tree","HEAD:packages").splitlines() if ("packages/"+l.split("\t")[1]) not in unique}
    assert other_packages(host)==other_packages(base)
    assert tree(host,"packages/MediaPlayerCore")!=tree(base,"packages/MediaPlayerCore")
    assert tree(host,"rust")!=tree(base,"rust")
    assert not (native/"libloom_gpui.so").exists() and not (native/"libloom_bridge.a").exists()
    assert not any((p/"rust/app/build/libloom_bridge.a").exists() for p in [host,base])
    proofs={"platform":platform.platform(),"tools":(logs/"toolchain").read_text(),
            "ios":env["IOS"],"loom":env["LOOM"],"native":sha(native/"libclient_native.a"),
            "driver":DRIVER,"benchmark":sha(HERE/"ReleasePlayer.inc"),
            "cpu_count":os.cpu_count(),"cpu_model":next((l for l in Path("/proc/cpuinfo").read_text().splitlines() if l.startswith("model name")),"unknown"),
            "available_cores":sorted(os.sched_getaffinity(0))}
    (logs/"hardware.txt").write_text(sp.check_output(["lscpu"],text=True))

    # Use one local dependency graph under a runner-only directory. Product checkouts stay immutable.
    qa=root/"bench"
    qa.mkdir()
    for item in host.iterdir():
        if item.name not in (".git","packages","rust"): (qa/item.name).symlink_to(item,target_is_directory=item.is_dir())
    def ignored(directory,names):
        blocked={".git",".build",".swiftpm"}
        if Path(directory)==host/"packages": blocked.update(p.split("/")[1] for p in unique)
        return blocked.intersection(names)
    shutil.copytree(host/"packages",qa/"packages",symlinks=True,ignore=ignored)
    engine=Path(env["RUNNER_TEMP"])/"engine"
    # The generated engine manifest embeds its absolute PlatformServices path. Generate just that
    # manifest for the QA workspace from the stock stage tool and verify this is the only difference.
    sys.path.insert(0,str(host/"tools/engine"))
    import stage
    old=engine/"Package.swift"
    stage.SERVICES=qa/"packages/PlatformServices"
    expected=old.read_text().replace(str(host/"packages/PlatformServices"),str(stage.SERVICES))
    assert stage.manifest()==expected and expected!=old.read_text()
    # Only the path in the generated runner manifest changes. Preserve links to the generation cache.
    old.write_text(expected)
    bench_engine=engine
    sys.path.insert(0,str(host/"packages/TelegramHost"))
    import build
    env.update(build.variables(bench_engine,native,native))
    env.update(TELEGRAM_RUST_STANDALONE="1",LANG="C.UTF-8")
    env["LD_LIBRARY_PATH"]=os.pathsep.join([str(native),env["CLIENT_CALLS_LIBRARY"]])
    assert not env.get("SWIFTFLAGS")
    package=qa/"packages/MediaPlayerCore"
    scratch=root/"swift-release"
    args=["swift","build","--manifest-cache","none","--disable-build-manifest-caching","--package-path",str(package),
          "--scratch-path",str(scratch),"-j","4","-c","release","-Xswiftc","-enable-testing"]
    proofs["build"]=args
    programs={}
    reference=None
    for side,source in (("A",base),("B",host)):
        lib=root/("bridge-"+side)
        archive=lib/"libloom_bridge.a"
        assert archive.is_file() and (lib/"revision").read_text().splitlines()==[git(source,"rev-parse","HEAD"),env["LOOM"]]
        assert (lib/"toolchain").read_bytes()==(logs/"toolchain").read_bytes()
        assert sha(archive)==(lib/"sha256").read_text().split()[0]
        assert exports_step(archive)==(side=="B")
        local=dict(env,LOOM_RUST_LIBRARY=str(lib))
        for subdir in sorted(unique):
            dest=qa/subdir
            assert dest.parent==qa/"packages" and not dest.is_symlink()
            if dest.exists(): shutil.rmtree(dest)
            shutil.copytree(source/subdir,dest,symlinks=True,copy_function=shutil.copyfile)
            for original in (source/subdir).rglob("*"):
                if original.is_file(): assert sha(original)==sha(dest/original.relative_to(source/subdir))
        target=package/"Tests/MediaPlayerCoreTests/RecordedPlayerTests.swift"
        assert not target.exists()
        target.write_bytes((HERE/"RecordedPlayerTests.swift").read_bytes()+(HERE/"ReleasePlayer.inc").read_bytes())
        start=time.monotonic()
        text=execute(logs/f"compile-{side}.log",[*args,"--build-tests"],local,qa,6900)
        print(text[-350:],flush=True)
        assert not any("error:" in l for l in text.splitlines())
        outputs=[p for p in scratch.glob("*/release") if p.is_dir() and (p/"description.json").is_file()]
        assert len(outputs)==1,outputs
        bindir=outputs[0]
        config=json.loads((bindir/"description.json").read_text())
        commands=[c for c in config.get("swiftCommands",{}).values() if c.get("moduleName")=="MediaPlayerCore"]
        # SwiftPM can use a separate optimized command map. Never accept a debug artifact.
        if not commands:
            commands=[c for group in config.values() if isinstance(group,dict) for c in group.values()
                      if isinstance(c,dict) and c.get("moduleName")=="MediaPlayerCore"]
        arguments=[a for c in commands for a in c.get("otherArguments",[])]
        if arguments:
            assert "-O" in arguments and "-Onone" not in arguments and "-DDEBUG" not in arguments and "-enable-testing" in arguments,arguments
        assert bindir.name=="release" and "Building for debugging" not in text
        runnable=[]
        for p in bindir.iterdir():
            if not (p.is_file() and os.access(p,os.X_OK) and "Test" in p.name and (p.suffix==".xctest" or "runner" in p.name)): continue
            if "MediaPlayerCore" not in p.name: continue
            listing=sp.run(["xvfb-run","-a",p,"--list-tests"],cwd=qa,env=local,stdout=sp.PIPE,stderr=sp.STDOUT,text=True,timeout=45)
            if not listing.returncode and "RealPlayerPerformanceTests/testPlaybackObservations" in listing.stdout:
                runnable.append(p)
        assert len(runnable)==1,(runnable,[p.name for p in bindir.iterdir() if "runner" in p.name or p.suffix==".xctest"])
        linked=runnable[0]
        folder=root/("frozen-"+side)
        folder.mkdir()
        executable=folder/linked.name
        shutil.copy2(linked,executable)
        for directory in bindir.glob("*.resources"):
            if directory.is_dir(): shutil.copytree(directory,folder/directory.name,symlinks=True)
        assert exports_step(executable)==(side=="B")
        libs=sp.check_output(["ldd",str(executable)],env=local,text=True)
        assert not any(x in libs for x in ["not found","libloom_gpui","libloom_bridge"])
        (logs/f"ldd-{side}.txt").write_text(libs)
        driver,bench=driver_and_bench(executable,local,qa)
        proofs[side]=dict(source=git(source,"rev-parse","HEAD"),trees={p:tree(source,p) for p in sorted(unique|{"rust"})},
                          bridge=sha(archive),runner=sha(executable),test=bench,verify=driver,compile_seconds=time.monotonic()-start,
                          flags=[a for a in arguments if a in ("-enable-testing","-O","-Onone","-DDEBUG")])
        programs[side]=([str(executable),bench],local)
        log=logs/f"verify-{side}.log"
        execute(log,["xvfb-run","-a",str(executable),driver],local,qa,110)
        tsv=logs/f"verify-{side}.tsv"
        trace.collect(log,"player","testPlayerThroughDecoderAndClock",tsv)
        assert sha(tsv)==GOLDEN
        if reference: trace.compare(reference,tsv)
        reference=tsv
        # Ensure the next independent link cannot silently reuse the first executable.
        if side=="A": linked.unlink()
        dump(logs/"release-proof.json",proofs)
    assert proofs["A"]["runner"]!=proofs["B"]["runner"] and proofs["A"]["bridge"]!=proofs["B"]["bridge"]
    for p in [base,host]: git(p,"diff","--exit-code","--ignore-submodules=all","HEAD")
    runs=[]
    for slot,side in enumerate(bench_report.ORDER):
        program,local=programs[side]
        log=logs/f"run-{slot:02d}-{side}.log"
        output=execute(log,["xvfb-run","-a",*program],local,qa,120)
        runs.append(dict(side=side,**bench_report.read(output)))
    for side,(program,local) in programs.items():
        assert sha(Path(program[0]))==proofs[side]["runner"]
        assert sha(Path(local["LOOM_RUST_LIBRARY"])/"libloom_bridge.a")==proofs[side]["bridge"]
    data,report=bench_report.report(runs,proofs)
    dump(logs/"statistics.json",data)
    dump(logs/"measurements.json",runs)
    (logs/"summary.md").write_text(report)
    assert bench_report.audit(logs)==report
    print(report,flush=True)
    with open(env["GITHUB_STEP_SUMMARY"],"a") as summary: summary.write(report)
if __name__=="__main__": main()
