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
        .package(name: "LoomDesktop", path: "../Loom/Devkit/desktop"),
        .package(name: "PlatformIsolation", path: "../PlatformIsolation"),
        .package(name: "ImageDecodeXPC", path: "../ImageDecodeXPC"),""")
contents = contents.replace(test_target,test_target + """
            .product(name: "ApiCredentials", package: "ApiCredentials"),
            .product(name: "ImageDecodeXPC", package: "ImageDecodeXPC"),
            .product(name: "TelegramMediaImages", package: "TelegramMediaImages"),
            .product(name: "ChatMessageContent", package: "ChatMessageContent"),
            .product(name: "ColorPalette", package: "ColorPalette"),
            .product(name: "LoomDesktopHost", package: "LoomDesktop"),
            .product(name: "LoomRenderer", package: "Loom"),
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
ENV.pop("TELEGRAM_RUST_STANDALONE",None)
WINDOW_HOST=True
FLAGS+=["-Xlinker","-L"+str(LIB),"-Xlinker","-lloom_gpui","-Xswiftc","-use-ld=lld","-Xlinker","-z","-Xlinker","nostart-stop-gc","-Xlinker","-lfreetype","-Xlinker","-lfontconfig"]
ENV.update(LIBGL_ALWAYS_SOFTWARE="1",WGPU_BACKEND="vulkan")
scan = r"""
from PIL import Image
import sys,hashlib,json
with Image.open(sys.argv[1]) as img:
    assert img.format=="PNG"
    img=img.convert('RGBA')
    total=img.width*img.height
    green=magenta=0
    for r,g,b,a in img.getdata():
        if a<200: continue
        if g-max(r,b)>80:green+=1
        if min(r,b)-g>80:magenta+=1
    print(json.dumps(dict(width=img.width,height=img.height,green=green,magenta=magenta,
        pixels=total,rgba=hashlib.sha256(img.tobytes()).hexdigest())))
"""
def get_images(profile, key):
    records={}
    for role in ["loadImage","tile","list","screen"]:
        path=profile/(key+"-"+role+".png")
        if not path.exists():continue
        assert path.stat().st_size<4*1024*1024
        props=json.loads(sp.check_output(["/usr/bin/python3","-B","-c",scan,str(path)],text=True))
        props["encoded"]=n.digest(path)
        records[role]=props
        report("    "+key+" "+role+" "+json.dumps(props,sort_keys=True))
    return records
try:
    complete=test.read_text()
    try:
        build_tests()
        actual=n.digest(test)
    except SystemExit:
        log=LOG/"FeatureScreensUI-build.log"
        if "ChannelProbe.swift:" not in log.read_text(errors="replace"):raise
        log.rename(LOG/"FeatureScreensUI-page-build.log")
        report("The page XCTest did not compile. Collecting only first-image diagnostics. Missing captures remain a failing check.")
        a=complete.index("    private func renderFirst(")
        b=complete.index("    func testChannelWallpaperFileSurvives",a)
        reduced=complete[:a]+complete[a:complete.index("\n",a)]+"\n    }\n"+complete[b:]
        test.write_text(reduced.replace("@testable import LoomRenderer\n",""))
        actual=n.digest(test)
        try: build_tests()
        finally: test.write_text(complete)
    executables=[f for f in (PACKAGE_PATH/".build").rglob("*") if (f.name=="FeatureScreensUITests-test-runner" or f.suffix==".xctest") and f.is_file()]
    exe=next((x for x in executables if x.name=="FeatureScreensUITests-test-runner"),None) or executables[0]
    assert "libloom_gpui.so" in sp.check_output(["readelf","-d",str(exe)],text=True)
    report("Executable links libloom_gpui.so; source and native hashes recorded.")
    result=dict(source=os.environ["SOURCE"],test=n.digest(test),compiled=actual,service=n.digest(service),
                input=n.digest(LOG/"synthetic.png"),executable=n.digest(exe),cases={})
    for key,case in [("imported","testChannelWallpaperFileSurvivesConfirmationAndReopening"),
                     ("installed","testInstalledWallpaperIsVisibleOnFirstChannelRecord")]:
        profile=ROOT/("picture-"+key)
        profile.mkdir()
        image=profile/"selected.png"
        image.write_bytes(png)
        dest=LOG/"frames"
        dest.mkdir(exist_ok=True)
        ENV.update(CHANNEL_PNG=str(image),CHANNEL_HELPERS=str(helpers),
                   TG_ISOLATED_PROFILE="channel-display-"+key,XDG_DATA_HOME=str(profile),
                   XDG_RUNTIME_DIR=str(profile),TILE_PICTURES=str(dest))
        code,lines=run(key,["xvfb-run","-a","-s","-screen 0 1600x1000x24",
                         "swift","test","--skip-build",*FLAGS,"--filter",case],6)
        events=[m.groups() for line in lines if (m:=EVENT.match(line))]
        facts=[line for line in lines if line.startswith("CHANNEL ")]
        report("\n".join("    "+s for s in facts))
        records=get_images(dest,key)
        errors=[]
        if code!=0 or [e[1] for e in events]!=["started","passed"]:errors.append("XCTest")
        if image.exists():errors.append("original input still present")
        if "CHANNEL process ImageDecodeService" not in facts:errors.append("decoder")
        if not any(s.startswith("CHANNEL first "+key) for s in facts):errors.append("missing first values")
        if SIDE=="before":
            if "loadImage" in records or "CHANNEL no supplied image "+key not in facts:errors.append("missing fallback proof")
        else:
            if "loadImage" not in records:errors.append("missing loadImage")
            for role,props in records.items():
                if min(props["green"],props["magenta"])<2500:errors.append("photo missing in "+role)
        if "tile" not in records or "list" not in records:errors.append("missing page capture")
        result["cases"][key]=dict(code=code,events=events,observations=facts,images=records,errors=errors)
        (LOG/"channel-frames.json").write_text(json.dumps(result,sort_keys=True,indent=2))
    broken={k:v["errors"] for k,v in result["cases"].items() if v["errors"]}
    assert not broken,broken
finally:
    verify_sources()
