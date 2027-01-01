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
# Fresh processes and independent offline settings for each combination.
inspect = r"""
from pathlib import Path
from PIL import Image
import sys,hashlib,json
p=Path(sys.argv[1])
raw=p.read_bytes()
with Image.open(p) as src:
    w,h=src.size
    if p.name=="selected.png": assert (w,h) in [(1200,1520),(2048,4097)]
    else: assert 20<=w<=4096 and 20<=h<=4096
    img=src.convert("RGB")
    pixels=img.tobytes()
    assert len(pixels)==3*w*h
    green,magenta=0,0
    for y in range(1,8):
        for x in [2,3,5,6]:
            r,g,b=img.getpixel((w*x//8,h*y//8))
            if x<4 and g-max(r,b)>50:green+=1
            if x>4 and min(r,b)-g>50:magenta+=1
    print(json.dumps(dict(width=w,height=h,format=src.format,bytes=len(raw),
          encodedSHA256=hashlib.sha256(raw).hexdigest(),pixels=w*h,
          rgbSHA256=hashlib.sha256(pixels).hexdigest(),green=green,magenta=magenta)))
"""
def measure(path):
    return json.loads(sp.check_output(["/usr/bin/python3","-B","-c",inspect,str(path)],text=True))

def pattern(w,h):
    # A unique two-colour picture with structured highlights crossing the crop.
    def sample(x,y):
        v=(x*13+y*23+x*y)%33
        return bytes((13+v,242-v,21+v) if x<w//2 else (235-v,22+v,222-v))
    rows=[]
    for y in range(0,h,11):
        row=b"\0"+b"".join(sample(x,y)*min(11,w-x) for x in range(0,w,11))
        rows.extend([row]*min(h-y,11))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(b"".join(rows)))+chunk(b"IEND",b"")

def capture(label,width,height,blur,channel):
    profile=ROOT/("fixture-"+label)
    profile.mkdir()
    original=profile/"selected.png"
    original.write_bytes(pattern(width,height))
    outcome=dict(input=measure(original),blur=blur,channel=channel,stages={},errors=[])
    errors=outcome["errors"]
    ENV.update(CHANNEL_PNG=str(original),CHANNEL_HELPERS=str(helpers),
               TG_ISOLATED_PROFILE="saved-"+label,XDG_DATA_HOME=str(profile),
               PIXEL_BLUR=str(int(blur)),PIXEL_CHANNEL=str(int(channel)))
    for stage,case in [("applied","testStorePhoto"),("cold","testOpenStoredPhoto")]:
        directory=profile/stage
        directory.mkdir()
        ENV.update(PIXEL_OUTPUT=str(directory))
        name=label+"-"+stage
        code,lines=run(name,["xvfb-run","-a","-s","-screen 0 1600x1000x24",
                        "swift","test","--skip-build",*FLAGS,"--filter",case],5)
        events=[m.groups() for line in lines if (m:=EVENT.match(line))]
        facts=[line for line in lines if line.startswith("CHANNEL ")]
        records={}
        outcome["stages"][stage]=dict(code=code,events=events,observations=facts,files=records)
        report("\n".join("    "+label+" "+stage+" "+line for line in facts))
        if code or [e[1] for e in events]!=["started","passed"] or not all(e[0].endswith(case) for e in events):
            errors.append(name+" XCTest")
        if "CHANNEL persisted selection verified "+stage not in facts or "CHANNEL process ImageDecodeService" not in facts:
            errors.append(name+" did not confirm selection and decoder")
        if original.exists(): errors.append(name+" original remained available")
        for role in ["resource","thumbnail","light","dark"]:
            path=directory/role
            if not path.is_file():
                errors.append(name+" missing "+role)
                continue
            try:
                record=measure(path)
            except Exception:
                errors.append(name+" unreadable "+role)
                continue
            records[role]=record
            if min(record["green"],record["magenta"])!=14: errors.append(name+" wrong content "+role)
            if (role=="thumbnail")!=(max(record["width"],record["height"])<=90):
                errors.append(name+" wrong dimensions "+role)
            report("    "+name+" "+role+" "+json.dumps(record,sort_keys=True))
    if outcome["stages"]["applied"]["files"]!=outcome["stages"]["cold"]["files"]:
        errors.append(label+" stored files changed at restart")
    return outcome
try:
    build_tests()
    outcome=dict(source=os.environ["SOURCE"],test=n.digest(test),service=n.digest(service),cases={})
    for fixture in [("photo",1200,1520,False,False),("blur",1200,1520,True,False),
                    ("channel",1200,1520,False,True),("large",2048,4097,False,False)]:
        try: answer=capture(*fixture)
        except Exception as error:
            import traceback
            traceback.print_exc()
            answer=dict(errors=[str(error)[:250]])
        outcome["cases"][fixture[0]]=answer
        (LOG/"saved-pixels.json").write_text(json.dumps(outcome,indent=2,sort_keys=True))
    errors={key:value["errors"] for key,value in outcome["cases"].items() if value["errors"]}
    assert not errors,errors
    report("Verified selected wallpaper, cold start and encoded and RGB digests of all 32 stored images.")
finally:
    verify_sources()
