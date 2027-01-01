"""Run XCTest in an isolated copy using an already staged engine and a matching Rust bridge."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess as sp
import sys
import tempfile
import trace as records

D=Path(__file__).resolve().parent
def sha(file):
    digest=hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024),b""): digest.update(chunk)
    return digest.hexdigest()

def run():
    assert __debug__ and sys.flags.optimize == 0
    env=dict(os.environ)
    assert env.get("GITHUB_REPOSITORY")=="markovvii/telegram-macos"
    assert env.get("GITHUB_REF","").startswith("refs/heads/codex/qa28-player-")
    assert env.get("GITHUB_ACTIONS")=="true"
    root=Path(env["GITHUB_WORKSPACE"])
    app=root/"app"
    side=env["SIDE"]
    pcm=env.get("PCM","off")
    assert pcm in ["off","before","after"]
    logs=root/"logs"
    logs.mkdir(exist_ok=True)
    src=app/"packages/MediaPlayerCore"
    def git(*args):
        return sp.check_output(["git",*args],cwd=app,text=True).strip()
    def tree(name): return git("rev-parse","HEAD:"+name)
    assert side in ("before","after")
    assert git("rev-parse","HEAD")==env["SOURCE"]
    assert git("-C","packages/Loom","rev-parse","HEAD")==tree("packages/Loom")==env["LOOM"]
    if side=="before":
        assert tree("packages/MediaPlayerCore")==env["PLAYER_TREE"]
        assert tree("packages/MediaPlayerCore/Tests/MediaPlayerCoreTests/DecodedMediaTrackFrameBufferTests.swift")=="b0366f7c5695866802389fe556731a47b1b4ef0c"
    if pcm=="before":
        assert tree("packages/MediaPlayerCore/Sources/MediaPlayerAudio")=="97654772d42c8a796d8f48219865252e05063578"
        assert tree("packages/MediaPlayerCore/Tests/MediaPlayerAudioTests")=="c8ff4dcae0a7341f0119e2e6ba0757f189bbb6e0"
    libraries=root/"native"
    host=app/"packages/TelegramHost"
    linux=platform.system()=="Linux"
    bridge=app/"rust/app/build"/("libloom_bridge.a" if linux else "libloom_bridge.dylib")
    assert bridge.is_file()
    paths=["packages/MediaPlayerCore","packages/MediaDecodeXPC","packages/PlatformServices","packages/TelegramRust","rust","tools/engine","submodules/telegram-ios","packages/Loom"]
    paths+=["packages/MediaPlayerCore/Sources/MediaPlayerAudio","packages/MediaPlayerCore/Tests/MediaPlayerAudioTests"]
    proof={"pcm":pcm,"pcm_driver":sha(D/"PCMRecording.inc") if pcm!="off" else None,"trees":{p:tree(p) for p in paths},"source":env["SOURCE"],"bridge":sha(bridge),
           "driver":sha(D/"RecordedPlayerTests.swift"),"platform":platform.platform(),"side":side,
           "swift":sp.check_output(["swift","--version"],text=True)}
    if linux:
        engine=Path(env["RUNNER_TEMP"])/"engine"
        sys.path.insert(0,str(host))
        import build
        env.update(build.variables(engine,libraries,libraries))
        env.update(TELEGRAM_RUST_STANDALONE="1",LANG="C.UTF-8")
        env["LD_LIBRARY_PATH"]=os.pathsep.join([str(libraries),env["CLIENT_CALLS_LIBRARY"]])
        assert (engine/"Package.swift").is_file() and env["TELEGRAM_ENGINE"]==str(engine)
        assert not (libraries/"libloom_gpui.so").exists()
        assert git("-C","submodules/telegram-ios","rev-parse","HEAD")==env["IOS"]
        proof.update(ios=env["IOS"],client=sha(libraries/"libclient_native.a"))
    else:
        assert platform.system()=="Darwin" and not env.get("LOOM_PORTABLE")
    print("Verified",proof,flush=True)
    (logs/"proof.json").write_text(json.dumps(proof,indent=2,sort_keys=True))
    git("diff","--exit-code","--ignore-submodules=all","HEAD")

    with tempfile.TemporaryDirectory(prefix="CopiedPlayer",dir=app/"packages") as staging:
        package=Path(staging)
        for folder in ("Sources","Tests"): shutil.copytree(src/folder,package/folder)
        shutil.copyfile(src/"Package.swift",package/"Package.swift")
        tests=package/"Tests/MediaPlayerCoreTests"
        shutil.copyfile(D/"RecordedPlayerTests.swift",tests/"RecordedPlayerTests.swift")
        if side=="before":
            target=tests/"DecodedMediaTrackFrameBufferTests.swift"
            with target.open("ab") as file: file.write((D/"BufferRecording.inc").read_bytes())
        if pcm!="off":
            audio=package/"Tests/MediaPlayerAudioTests/MediaPlayerAudioRendererHeadlessTests.swift"
            assert audio.is_file()
            with audio.open("ab") as file:
                file.write((D/"PCMRecording.inc").read_bytes())
                if pcm=="before": file.write((D/"RingRecording.inc").read_bytes())
        assert all(sha(f)==sha(package/f.relative_to(src)) for f in (src/"Sources").rglob("*") if f.is_file())
        args=["--manifest-cache","none","--package-path",str(package),"--scratch-path",str(root/"scratch"),"-j","4"]
        def swift(label, command):
            cmd=(["xvfb-run","-a"] if linux else [])+["swift",*command,*args]
            if linux and command[0]=="test": cmd=["timeout","--kill-after=15","300",*cmd]
            print(label,cmd,flush=True)
            out=logs/(label+".log")
            with out.open("w") as log:
                result=sp.run(cmd,cwd=app,env=env,stdout=log,stderr=sp.STDOUT,timeout=3900)
            lines=out.read_text(errors="replace").splitlines()
            if result.returncode:
                selected=[l for l in lines if "error:" in l or "failed" in l or "Expected " in l]
                print("\n".join(selected[:21]+lines[-24:]), flush=True)
                raise RuntimeError(f"{label} exited with {result.returncode}")
            print("\n".join(lines[-7:]),flush=True)
            return out
        swift("compile",["build","--build-tests"])
        groups=[("player","testPlayerThroughDecoderAndClock")]
        if side=="before": groups.insert(0,("buffer","testRecordedBufferDecisions"))
        if pcm!="off": groups.append(("pcm","testRecordedPCMOutput"))
        if pcm=="before": groups.append(("ring","testRecordedOriginalAudioState"))
        failures=[]
        counts={}
        for group,name in groups:
            try:
                pair=[]
                for repeat in (1,2):
                    try:
                        test=swift(f"{group}-{repeat}",["test","--skip-build","--filter",name])
                        transcript=logs/f"{group}-{repeat}.tsv"
                        counts[group]=records.collect(test,group,name,transcript)
                        pair.append(transcript)
                    except Exception as e:
                        failures.append(f"{group}-{repeat} {e}")
                if len(pair)!=2: raise RuntimeError(f"Incomplete pair for {group}")
                records.compare(*pair)
                shutil.copyfile(pair[0],logs/f"{group}.tsv")
            except Exception as e:
                print("Failed",group,e,flush=True)
                failures.append(str(e))
        # Reuse the compiled tests. Both complete suites run in fresh XCTest processes.
        if linux:
            specs=[("stock","MediaPlayerCoreTests","testPlayerThroughDecoderAndClock|testRecordedBufferDecisions",
                    20 if side=="before" else (10 if env["SOURCE"]=="bc93d2d527bce53af48d392c3fb7ab5bc95bb727" else None))]
            if pcm!="off":
                specs.append(("audio-stock","MediaPlayerAudioRendererHeadlessTests","testRecordedPCMOutput|testRecordedOriginalAudioState",29 if pcm=="before" else None))
            for label,group,skip,expected in specs:
                previous=None
                for attempt in (1,2):
                    name=f"{label}-{attempt}"
                    try:
                        log=swift(name,["test","--skip-build","--filter",group,"--skip",skip])
                        lines=log.read_text().splitlines()
                        passed=sorted(l.split("Test Case ",1)[1].split(" passed",1)[0].strip() for l in lines if "Test Case " in l and " passed" in l)
                        assert len(passed)==len(set(passed))>0 and any("0 failures" in l for l in lines)
                        assert all(method not in row for method in skip.split("|") for row in passed)
                        if expected is not None: assert len(passed)==expected,(group,len(passed),expected)
                        if label=="stock" and expected==10:
                            for test in ("testAVideoWithSoundGoesPastItsFirstFrameWithoutAnOutput",
                                         "testSeekingWhilePublishingTheFirstStatusKeepsTheReplacementSource",
                                         "testALateEndDoesNotLoopAPausedVideo"):
                                assert any(test in row for row in passed),test
                        if previous is not None: assert previous==passed
                        previous=passed
                        counts[name]=len(passed)
                    except Exception as e:
                        failures.append(f"{name} {e!r}")
        (logs/"summary.json").write_text(json.dumps({"counts":counts,"failures":failures},indent=2))
        if failures: raise RuntimeError(failures)
    assert git("rev-parse","HEAD")==proof["source"] and sha(bridge)==proof["bridge"]
    git("diff","--exit-code","--ignore-submodules=all","HEAD")
    git("-C","packages/Loom","diff","--exit-code","HEAD")
    print("PASS",counts,flush=True)

if __name__=="__main__": run()
