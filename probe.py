from pathlib import Path
import collections, json, os, re, subprocess as sp, sys, shutil, plistlib
from types import SimpleNamespace
import native as n

ROOT, APP, LOG = n.p.ROOT, n.p.APP, n.p.LOG
SIDE, PACKAGE = os.environ["SIDE"], sys.argv[1]
PACKAGE_PATH = APP / "packages/FeatureChannelQA"
FLAGS = ["--manifest-cache", "none", "--package-path", str(PACKAGE_PATH), "-j", "4"]
if PACKAGE in ("TelegramTheme", "TelegramMedia", "InputDataUI", "ChatHistoryModel"):
    FLAGS += ["--scratch-path", str(ROOT / "common-swift")]
FULL = os.environ["KIND"] == "full"
ENV = dict(os.environ, LANG="C.UTF-8", TELEGRAM_RUST_STANDALONE="1")
BRIDGE = str(APP / "rust/app/build")
LIB = ROOT / "native"
HOST = APP / "packages/TelegramHost"
sys.path.insert(0,str(HOST))
import build
if FULL:
    engine = Path(os.environ["RUNNER_TEMP"]) / "engine"
    ENV.update(build.variables(engine, LIB, LIB))
    assert ENV["TELEGRAM_ENGINE"] == str(engine) and (engine / "Package.swift").is_file()
    assert ENV["CLIENT_NATIVE_LIBRARY"] == str(LIB)
    assert ENV["LOOM_HOST_LIBRARY"] == str(LIB)
    ENV["LD_LIBRARY_PATH"] = os.pathsep.join([str(LIB), ENV["CLIENT_CALLS_LIBRARY"]])
    print("Using staged engine with", ENV["TELEGRAM_ENGINE"], ENV["CLIENT_CALLS_LIBRARY"])
WINDOW_HOST = PACKAGE == "TelegramHost" and ENV.get("WP_WINDOW_HOST") == "1"
if WINDOW_HOST:
    # packages/TelegramHost/build.py removes this setting. The window library
    # already contains both telegram-rust and the GPUI renderer.
    ENV.pop("TELEGRAM_RUST_STANDALONE", None)
if PACKAGE == "TelegramHost":
    info = build.app_information(HOST, "Debug")
    FLAGS += ["-Xswiftc","-D" + info["SOURCE"], "-Xswiftc","-use-ld=lld",
              "-Xlinker","-z","-Xlinker","nostart-stop-gc", "-Xlinker","-lfreetype","-Xlinker","-lfontconfig"]
    ENV.update(LIBGL_ALWAYS_SOFTWARE="1", WGPU_BACKEND="vulkan")
    ENV["XDG_RUNTIME_DIR"] = str(ROOT / "xdg")
    Path(ENV["XDG_RUNTIME_DIR"]).mkdir(mode=0o700,exist_ok=True)
EVENT = re.compile(r"^Test Case '([^']+)' (started|passed|failed|skipped)\b")

def report(text):
    print(text, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(text,file=out)

def run(label, command, minutes=24):
    out = LOG / (PACKAGE + "-" + label + ".log")
    print("Running", *command, flush=True)
    with out.open("wb") as stream:
        r = sp.run(["timeout","-k","15",f"{minutes}m", *command],
                   cwd=PACKAGE_PATH, env=ENV, stdout=stream, stderr=sp.STDOUT)
    lines = out.read_text(errors="replace").splitlines()
    print("\n".join(s[:280] for s in lines[-6:]))
    if r.returncode:
        wanted = [s for s in lines if "error:" in s or "undefined reference to" in s or "fatal error" in s.lower() or "unexpected signal" in s]
        print("\n".join(s[:360] for s in dict.fromkeys(wanted[:13])))
    return r.returncode,lines

def build_tests():
    code, lines = run("build",["xvfb-run","-a","swift","build","--build-tests",*FLAGS],90)
    if code and not WINDOW_HOST and any("undefined reference" in line and "loom_" in line for line in lines):
        report(f"**{PACKAGE}** did not link the Rust bridge in the original build. Recording a separate diagnostic with explicit bridge linkage.")
        (LOG / (PACKAGE+"-bridge.txt")).write_text("Explicit linkage diagnostic")
        FLAGS.extend(["-Xlinker","-L"+BRIDGE, "-Xlinker","-lloom_bridge"])
        code,_ = run("bridge-build",["xvfb-run","-a","swift","build","--build-tests",*FLAGS],55)
    if code and PACKAGE == "FeatureScreensUI" and any("/Tests/FeatureScreensUITests/SidebarUI/" in x and "error:" in x for x in lines):
        # A failed emit-module in a sibling target can stop SwiftPM early. Finish
        # only the unmodified product in that same scratch directory and keep
        # the original test failure, even when the product succeeds.
        product,_ = run("product-build",["xvfb-run","-a","swift","build","--target",PACKAGE,*FLAGS],30)
        report(f"**{PACKAGE}** standalone product target exited {product}. Test build still failed with {code}.")
    if code: sys.exit(f"{PACKAGE} build failed with status {code}")
    if PACKAGE == "TelegramHost":
        configure_host()

service_trees={'ImageDecodeXPC': '8c77f447a54254c5fa02ade9fb3d32a7c82d6b01', 'PlatformIsolation': '380cd6999f538809d2eb47c6bf88a86b6cfe8e8b', 'ApiCredentials': '01d2ca17292df162354606505f008d7e926603aa'}
import struct, zlib
assert FULL and PACKAGE == "FeatureScreensUI"
n.source()
source = APP / "packages" / PACKAGE
checks = ROOT / "checks"
helpers = ROOT / "helpers"
service = helpers / "ImageDecodeService"
proof = json.loads((helpers/"proof.json").read_text())
assert proof["source"] == n.BASE and proof["inputs"] == n.INPUTS
assert n.digest(service) == proof["ImageDecodeService"]
service.chmod(0o755)
for folder in ("ImageDecodeXPC", "PlatformIsolation", "ApiCredentials"):
    assert n.git("rev-parse","HEAD:packages/"+folder) == service_trees[folder]
report("Isolated ImageDecodeService SHA256 " + n.digest(service))
shutil.copytree(source,PACKAGE_PATH,ignore=shutil.ignore_patterns(".build",".swiftpm"))
manifest = PACKAGE_PATH / "Package.swift"
contents = manifest.read_text()
new_packages = '.package(name: "LockdownMode", path: "../LockdownMode"),'
test_target = 'name: "FeatureScreensUITests",\n        dependencies: ['
assert contents.count(new_packages) == contents.count(test_target) == 1
contents = contents.replace(new_packages,new_packages + """
        .package(name: "ColorPalette", path: "../ColorPalette"),
        .package(name: "PlatformIsolation", path: "../PlatformIsolation"),
        .package(name: "ImageDecodeXPC", path: "../ImageDecodeXPC"),""")
contents = contents.replace(test_target,test_target + """
            .product(name: "ApiCredentials", package: "ApiCredentials"),
            .product(name: "ImageDecodeXPC", package: "ImageDecodeXPC"),
            .product(name: "TelegramMediaImages", package: "TelegramMediaImages"),
            .product(name: "ChatMessageContent", package: "ChatMessageContent"),
            .product(name: "ColorPalette", package: "ColorPalette"),
            .product(name: "IsolatedProcess", package: "PlatformIsolation"),""")
# Keep the existing helpers unchanged, with the standard UI-context conformance.
fixtures = ["FeatureTestAccountContext.swift","FeatureTestWindow.swift","FeatureScreensTestTheme.swift",
            "AudioPlayerUI/AudioPlaybackSnapshotTests.swift","ChannelProbe.swift"]
for file in fixtures[:-1]: assert (source / "Tests/FeatureScreensUITests" / file).is_file()
target='        exclude: portableOnly ? ["CrashRecoveryUI/CrashMarkerTests.swift", "MediaRecorderUI/VideoRecorderPreviewTests.swift"] : [],'
assert contents.count(target)==1
contents=contents.replace(target,target+"\n        sources: "+json.dumps(fixtures)+",")
report("Narrow test target. Only " + ", ".join(fixtures) + " are compiled within FeatureScreensUITests.")
manifest.write_text(contents)
test = PACKAGE_PATH / "Tests/FeatureScreensUITests/ChannelProbe.swift"
assert not test.exists()
shutil.copyfile(checks/test.name, test)
def verify_sources():
    sp.run(["diff","-qr",source/"Sources",PACKAGE_PATH/"Sources"],check=True)
    sp.run(["diff","-qr","--exclude=ChannelProbe.swift",source/"Tests",PACKAGE_PATH/"Tests"],check=True)
    assert n.digest(test)==n.digest(checks/test.name)
    n.source()
verify_sources()
def chunk(name,data):
    return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data))
w,h = 1200,1520
header = struct.pack(">IIBBBBB",w,h,8,2,0,0,0)
row = b"\x00"+bytes([20,234,44])*(w//2)+bytes([231,26,212])*(w//2)
png = b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",header)+chunk(b"IDAT",zlib.compress(row*h))+chunk(b"IEND",b"")
(LOG/"synthetic.png").write_bytes(png)
report("Extra test-only channel probe, " + os.environ["SOURCE"] + ". Synthetic 1200×1520 PNG SHA256 " + n.digest(LOG/"synthetic.png"))
report("XCTest SHA256 " + n.digest(test))
def exercise(case,label,stages):
    profile = ROOT / ("synthetic-"+label)
    profile.mkdir()
    image = profile / "selected.png"
    image.write_bytes(png)
    ENV.update(CHANNEL_PNG=str(image),CHANNEL_HELPERS=str(helpers),
               TG_ISOLATED_PROFILE="channel-"+label, XDG_DATA_HOME=str(profile))
    code, lines = run("channel-"+label,["xvfb-run","-a","-s","-screen 0 1600x1000x24",
                    "swift","test","--skip-build",*FLAGS,"--filter",case],6)
    events = [m.groups() for line in lines if (m:=EVENT.match(line))]
    probes = [line for line in lines if line.startswith("CHANNEL ")]
    errors = []
    def expect(ok,what):
        if not ok: errors.append(what)
    expect(not code, "Test exited with " + str(code))
    expect(len(events)==2 and events[0][1]=="started" and events[1][1]=="passed"
           and events[0][0]==events[1][0] and events[0][0].endswith(case),"XCTest did not pass exactly one expected case")
    expect(not image.exists(),"Source file still present")
    expect("CHANNEL process ImageDecodeService" in probes, "No real decoder launch")
    pixels=[p.split()[2] for p in probes if p.startswith("CHANNEL pixels ")]
    expect(sorted(pixels)==sorted(stages), "Incomplete stage coverage")
    for p in probes:
        if p.startswith("CHANNEL pixels "): expect(p.endswith(" 12 12"),"Pixel mismatch: "+p)
    if label=="installed":
        for style in ["light","dark"]:
            expect("CHANNEL installed before "+style+" disk true memory false" in probes,"Initial cache state "+style)
        expect(any(p.startswith("CHANNEL installed record 1 onMain true name channelWallpaper:custom:") for p in probes),
               "Missing installed image on first loaded record")
        expect(any(p.startswith("CHANNEL installed callback resourceMatches true records ") for p in probes),
               "Installed resource did not survive")
    else:
        expect(probes.count("CHANNEL event done applied onMain true")==1,"No unique on-main apply event")
        expect(any(p.startswith("CHANNEL callback file image/jpeg ") and p.endswith("resourceMatches true") for p in probes),
               "Imported resource did not survive")
    report("\n".join("    "+s for s in probes+errors))
    return dict(case=case, code=code, errors=errors),events,probes
cases = [
    ("testChannelWallpaperFileSurvivesConfirmationAndReopening", "imported",
     ["preview","tile","cached-light","cached-dark","reopened","warmed-theme","warmed-tile"]),
    ("testInstalledWallpaperIsVisibleOnFirstChannelRecord", "installed", ["installed-cold"]),
]
try:
    build_tests()
    outcome = dict(source=os.environ["SOURCE"],test=n.digest(test), service=n.digest(service),
                   png=n.digest(LOG/"synthetic.png"),exit=1,events=[],observations=[],runs=[])
    for case,label,stages in cases:
        try:
            status,events,observations=exercise(case,label,stages)
        except Exception as e:
            status,events,observations=dict(case=case,code=-1,errors=[str(e)]),[],[]
            report("Harness failure "+case+" "+repr(e))
        outcome["runs"].append(status)
        outcome["events"].extend(events)
        outcome["observations"].extend(observations)
        outcome["exit"]=int(len(outcome["runs"])!=len(cases) or any(t["errors"] for t in outcome["runs"]))
        (LOG/"channel-summary.json").write_text(json.dumps(outcome,indent=2))
    assert outcome["exit"]==0,outcome["runs"]
    report("Isolated imported and installed files passed in two processes with distinct data directories.")
finally:
    verify_sources()
