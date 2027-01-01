"""Exercise the unmodified player on macOS, using the official portable engine and renderer clocks."""
import hashlib, json, os, platform, re, shutil, subprocess as sp, sys, time
from pathlib import Path
import trace

HERE=Path(__file__).resolve().parent
GOLDEN="2b953a3032266cc82b9c3cb6784c56c220dbbbb3ffb12e56ff1833bf153ccc81"
DRIVER="dd9df78529c43d36d37573da5b17fb225b510e7e97e0be3402b9cf2c6c6302fe"
REF="d0fe03c655c556801a6fdcc7ea67701da1452801"
def sha(p):
    with p.open("rb") as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
        return h.hexdigest()
def git(repo,*args):
    return sp.check_output(["git",*args],cwd=repo,text=True).strip()
def tree(repo,p): return git(repo,"rev-parse","HEAD:"+p)
def dump(path,value): path.write_text(json.dumps(value,indent=2,sort_keys=True)+"\n")

def execute(log,cmd,env,cwd,timeout=3900):
    print("Running",log.name,list(map(str,cmd)),flush=True)
    with log.open("w") as out:
        result=sp.run(cmd,env=env,cwd=cwd,stdout=out,stderr=sp.STDOUT,timeout=timeout)
    text=log.read_text(errors="replace")
    if result.returncode:
        lines=text.splitlines()
        print("\n".join([l[:600] for l in lines if "error:" in l or "Expected " in l or " failed" in l][:20]+lines[-24:]),flush=True)
        raise RuntimeError(f"{log.name} exited with {result.returncode}")
    print(text[-485:],flush=True)
    return text

def main():
    assert __debug__ and sys.flags.optimize==0 and platform.system()=="Darwin" and platform.machine()=="arm64"
    env=dict(os.environ)
    assert env["GITHUB_ACTIONS"]=="true" and env["GITHUB_REPOSITORY"]=="markovvii/telegram-macos"
    assert env["GITHUB_REF"].startswith("refs/heads/codex/qa28-player-mac-")
    assert sha(HERE/"RecordedPlayerTests.swift")==DRIVER
    root=Path(env["GITHUB_WORKSPACE"])
    logs=root/"logs"
    host=root/"app"
    base=root/"original"
    assert REF==env["ORIGINAL"]==git(base,"rev-parse","HEAD")
    assert env["SOURCE"]==git(host,"rev-parse","HEAD")!=REF
    for p in ["packages/Loom","tools/engine","submodules","core-xprojects","third-party","packages/TelegramHost"]:
        assert tree(host,p)==tree(base,p),p
    assert git(host/"packages/Loom","rev-parse","HEAD")==tree(host,"packages/Loom")==env["LOOM"]
    assert git(host/"submodules/telegram-ios","rev-parse","HEAD")==env["IOS"]
    unique={"packages/MediaPlayerCore","packages/TelegramRust"}
    def other_packages(repo):
        return {l for l in git(repo,"ls-tree","HEAD:packages").splitlines() if ("packages/"+l.split("\t")[1]) not in unique}
    assert other_packages(host)==other_packages(base)
    assert tree(host,"packages/MediaPlayerCore")!=tree(base,"packages/MediaPlayerCore")
    assert tree(host,"rust")!=tree(base,"rust")
    qa=root/"bench"
    qa.mkdir()
    for item in host.iterdir():
        if item.name not in (".git","packages","rust"): (qa/item.name).symlink_to(item,target_is_directory=item.is_dir())
    def ignored(directory,names):
        blocked={".git",".build",".swiftpm"}
        if Path(directory)==host/"packages": blocked.update(p.split("/")[1] for p in unique)
        return blocked.intersection(names)
    shutil.copytree(host/"packages",qa/"packages",symlinks=True,ignore=ignored)
    engine=(Path(env["RUNNER_TEMP"])/"engine").resolve()
    sys.path.insert(0,str(host/"tools/engine"))
    import stage
    old=engine/"Package.swift"
    stage.SERVICES=qa/"packages/PlatformServices"
    expected=old.read_text().replace(str(host/"packages/PlatformServices"),str(stage.SERVICES.resolve()))
    assert stage.manifest()==expected and expected!=old.read_text()
    # Engine is generated under RUNNER_TEMP, shared for the two tests. Only its local services path differs.
    old.write_text(expected)
    sys.path.insert(0,str(host/"packages/TelegramHost"))
    import build
    import mac
    assert build.SYSTEM=="Darwin" and mac.DEPLOYMENT=="14.0" and "-DLOOM_PORTABLE" in mac.FLAGS
    os.environ.update(MACOSX_DEPLOYMENT_TARGET=mac.DEPLOYMENT,LOOM_PORTABLE="1",CARGO_PROFILE_RELEASE_STRIP="false")
    env=dict(os.environ)
    native=build.engine_library(engine,3)
    env.update(build.variables(engine,native,native))
    env.update(TELEGRAM_RUST_STANDALONE="1",CARGO_TARGET_DIR=str(root/"rust-target"))
    assert not env.get("SWIFTFLAGS")
    proofs={"platform":platform.platform(),"tools":(logs/"toolchain").read_text(),
            "ios":env["IOS"],"loom":env["LOOM"],"native":sha(native/"libclient_native.a"),
            "driver":DRIVER,"portableFlags":mac.FLAGS,"skipped":["MediaPlayerSurfaceTests.swift"],
            "helper":"Read private CMTimebase from the same MacAudio clock when LOOM_PORTABLE returns the wrapper"}
    package=qa/"packages/MediaPlayerCore"
    scratch=root/"swift-debug"
    cross=[]
    failures=[]
    for side,source in (("B",host),("A",base)):
        print("Checking",side,git(source,"rev-parse","HEAD"),flush=True)
        started=time.monotonic()
        for subdir in sorted(unique|{"rust"}):
            dest=qa/subdir
            assert dest.parent in (qa/"packages",qa) and not dest.is_symlink()
            if dest.exists(): shutil.rmtree(dest)
            shutil.copytree(source/subdir,dest,symlinks=True,copy_function=shutil.copyfile)
            for original in (source/subdir).rglob("*"):
                if original.is_file(): assert sha(original)==sha(dest/original.relative_to(source/subdir))
        rust=qa/"rust/app"
        lib=rust/"build"
        assert not (lib/"libloom_bridge.dylib").exists()
        local=dict(env,LOOM_RUST_LIBRARY=str(lib))
        execute(logs/f"fetch-{side}.log",["cargo","fetch","--locked","--manifest-path","Cargo.toml"],local,rust)
        execute(logs/f"rust-{side}.log",["bash","build.sh","arm64"],local,rust)
        archive=lib/"libloom_bridge.dylib"
        symbols=sp.check_output(["nm","-gU",str(archive)],text=True)
        assert any(l.endswith(" _telegram_player_step") for l in symbols.splitlines())==(side=="B")
        local["DYLD_LIBRARY_PATH"]=str(lib)
        target=package/"Tests/MediaPlayerCoreTests"
        surface=target/"MediaPlayerSurfaceTests.swift"
        assert tree(source,"packages/MediaPlayerCore/Tests/MediaPlayerCoreTests/MediaPlayerSurfaceTests.swift")=="4198860a15f7114dc3affb86121739467cb6635f"
        surface.unlink()  # AppKit layer geometry is unavailable to the portable host.
        support=target/"NativeTypesSupport.swift"
        native_types=support.read_text()
        cast="clock.nativeClock as! CMTimebase"
        assert native_types.count(cast)==1
        # The portable Mac bridge exposes the wrapper in nativeClock. Preserve direct CMTimebase assertions.
        helper="""({
            precondition(Platform.current is MacPlatform)
            let native = self.clock.nativeClock
            guard let real = Mirror(reflecting: native).children.first(where: { $0.label == "timebase" }) else {
                preconditionFailure("Missing underlying CMTimebase")
            }
            return real.value as! CMTimebase
        })()"""
        support.write_text("import PlatformMac\n"+native_types.replace(cast,helper))
        driver=target/"RecordedPlayerTests.swift"
        assert not driver.exists()
        shutil.copyfile(HERE/driver.name,driver)
        assert sha(driver)==DRIVER
        for original in (source/"packages/MediaPlayerCore").rglob("*"):
            if original.is_file() and original.name not in ["NativeTypesSupport.swift","MediaPlayerSurfaceTests.swift"]:
                assert sha(original)==sha(qa/original.relative_to(source))
        args=["--manifest-cache","none","--disable-build-manifest-caching","--package-path",str(package),
              "--scratch-path",str(scratch),"-j","3",*mac.FLAGS,"-Xlinker","-rpath","-Xlinker",str(lib)]
        log=logs/f"compile-{side}.log"
        try:
            execute(log,["swift","build","--build-tests",*args],local,qa,4550)
        except Exception as e:
            failures.append(str(e))
            continue
        proofs[side]=dict(source=git(source,"rev-parse","HEAD"),trees={p:tree(source,p) for p in sorted(unique|{"rust"})},
                          bridge=sha(archive),compile_seconds=time.monotonic()-started,helper=sha(support),counts={})
        dump(logs/"mac-proof.json",proofs)
        for group,pattern in (("driver-1","testPlayerThroughDecoderAndClock"),("driver-2","testPlayerThroughDecoderAndClock"),
                              ("core","MediaPlayerStatusTests|MediaPlayerTickTimerTests|MediaPlayerWithoutOutputTests|VideoPlayerProxyTests|DecodedMediaTrackFrameBufferTests"),
                              ("audio","MediaPlayerAudioRendererHeadlessTests"),("clock","MediaPlayerAudioRendererTests")):
            try:
                log=logs/f"{side}-{group}.log"
                text=execute(log,["swift","test","--skip-build","--filter",pattern,*args],local,qa,185)
                count=sum("Test Case " in l and " passed" in l for l in text.splitlines())
                assert count>0 and "0 failures" in text,(side,group,count)
                if group.startswith("driver"):
                    tsv=log.with_suffix(".tsv")
                    trace.collect(log,"player",pattern,tsv)
                    assert sha(tsv)==GOLDEN
                    if cross: trace.compare(cross[0],tsv)
                    cross.append(tsv)
                elif group=="clock":
                    for needle in ["testPlayerStartsOneRendererPerAudioSession","testQueuedRendererCallbackDoesNotRetainClosedPlayer"]:
                        assert any(needle in line and " passed" in line for line in text.splitlines())
                elif group=="core":
                    assert "testAVideoWithSoundGoesPastItsFirstFrameWithoutAnOutput" in text
                proofs[side]["counts"][group]=count
            except Exception as e:
                failures.append(f"{side}-{group} {e}")
            dump(logs/"mac-proof.json",proofs)
    for p in [base,host]: git(p,"diff","--exit-code","--ignore-submodules=all","HEAD")
    if failures: raise RuntimeError(failures)
    assert len(cross)==4 and proofs["A"]["bridge"]!=proofs["B"]["bridge"]
    print("PASS macOS",json.dumps(proofs),flush=True)
if __name__=="__main__": main()
