from pathlib import Path
import collections, json, os, re, subprocess as sp, sys, shutil, plistlib
from types import SimpleNamespace
import native as n

ROOT, APP, LOG = n.p.ROOT, n.p.APP, n.p.LOG
SIDE, PACKAGE = os.environ["SIDE"], sys.argv[1]
PACKAGE_PATH = APP / "packages" / PACKAGE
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

def configure_host():
    output = (HOST / ".build/debug").resolve()
    app = output / "Telegram"
    if not os.access(app, os.X_OK):
        code,_ = run("program",["swift","build","--product","Telegram", *FLAGS],45)
        if code: sys.exit("Missing Telegram host")
    if WINDOW_HOST:
        names = {"loom_page_open_hosted", "loom_host_page_element_picture"}
        renderer = LIB / "libloom_gpui.so"
        def functions(file, mode):
            symbols = sp.check_output(["nm","-D","-P",mode,str(file)],text=True)
            return sorted({entry.split()[0].split("@")[0] for entry in symbols.splitlines() if entry.strip()} & names)
        needed = sp.check_output(["readelf","-d",str(app)],text=True)
        proof = {"imports": functions(app,"--undefined-only"), "exports": functions(renderer,"--defined-only"),
                 "needsWindow": "libloom_gpui.so" in needed, "rendererSHA256": n.digest(renderer),
                 "appSHA256": n.digest(app), "source": ENV["SOURCE"]}
        report("TelegramHost ELF " + json.dumps(proof, sort_keys=True))
        (LOG / "host-linkage.json").write_text(json.dumps(proof,sort_keys=True))
        assert proof["needsWindow"] and proof["imports"] == proof["exports"] == sorted(names)
    build.pack_skins(SimpleNamespace(test=True,configuration="debug"), HOST / ".build", output)
    build.copy_data(APP,"Telegram-Mac/en.lproj/*",output)
    build.place_resources(LIB,LIB,output)
    build.copy_zoneinfo(output)
    build.copy_plane(output)
    (output / "Info.plist").write_bytes(plistlib.dumps(info))
    archive = ROOT / "helpers"
    if (archive / "proof.json").is_file():
        proof = json.loads((archive/"proof.json").read_text())
        assert proof["source"] == os.environ["SOURCE"] and proof["inputs"] == n.INPUTS
        for helper in ("DocumentFastService","ImageDecodeService"):
            f = archive / helper
            assert n.digest(f) == proof[helper]
            shutil.copyfile(f,output / helper)
            (output/helper).chmod(0o755)
            print(helper, proof[helper], flush=True)
    report("Executable SHA256 " + n.digest(app))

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

SELECTIONS = {
    "FeatureScreensUI": {"wallpaper": ("WallpaperLibraryTests",), "all": ()},
    "TelegramHost": {
        "picker": ("ScreensTests.testAChosenWallpaperIsKeptForTheNextStart",),
        "appearance": ("ScreensTests.testTheAppearancePageHasTheThemesOfTheAccountAndTheDrawnChat",),
        "cache": ("AccountMediaTests.testTheStartEncryptsPicturesAndWallpapersOfAnEarlierStart",
                  "AccountMediaTests.testMediaOfTheSettingsIsEncryptedToo"),
        "images": ("AccountMediaTests.testAPhotoIsScaledAndBlurred", "AccountMediaTests.testAPatternWallpaperIsDrawnFromItsSVG")
    },
    "TelegramMedia": {"cache": ("WallpaperCacheFilesTests","PNGHeaderDepthTests"),
                      "prepared": ("WallpaperPreparedImagesTests",)},
    "TelegramTheme": {"values": ("WallpaperValueTests",),
                      "prepared": ("ThemePortableTests.testAThemeKeepsItsPaletteAndSolidWallpaper",
                         "ThemePortableTests.testAPreparedWallpaperComesBackForTheSameSize",
                         "ThemePortableTests.testTheWallpaperThatWasOpenedLastStaysInTheCache",
                         "MediaCacheTests.testWallpaperCacheComparesKeysByValue")},
    "InputDataUI": {"request": ("ChatWallpaperRequestTests",)},
    "ChatUI": {"themes": ("PreparedChatThemesTests", "ThemeAccentTests.testBackgroundTintingWallpapersAndCache"),
               "messages": ("ChatScreenLoomTests.testColorHexAndWallpaperModesValuesAndImages",
                            "ChatHistoryMediaModeTests.testActionCardsSuggestedPhotoWallpaperGiftThemePhotoUpdateAndCommunity")},
    "ChatHistoryModel": {"channel": ("MessageEntryAdditionalDataTests.testWallpaperProjectionTracksPresenceAndComparesValuesAcrossUpdates",)},
    "LoomTelegramAPI": {"channel": ("LoomAppDataTests.testActionNormalizationAndScopes",
                              "LoomAppDataTests.testCommandDecodersAndHelperTypes",
                              "LoomAppDataTests.testReadNormalizationAndScopes",
                              "LoomAppDataTests.testWriteNormalizationAndScopes",
                              "LoomAppDataTests.testEveryAppDataSignatureRejectsMalformedArguments")},
    "SettingsUI": {"select": ("SelectColorStateTests", "SettingsStateTests.testSelectColorRestoresCurrentAndSavedValuesBeforeChanging",
                "SettingsStateTests.testSelectColorOnlyUsesCurrentOrAvailableGifts",
                "SettingsAgentThemeDesignTests.testWallpaperHasFourStopsThatKeepTextReadable")},
    "AppWiring": {"theme": ("DataWiringTests.testTheThemeOfDocumentsHasTheFontsAndTheChatColorsOfTheApp",
                         "DataWiringTests.testTheStartPageHasTheWallpaperOfTheSkin",
                         "PageWiringTests.testANewThemeUncoversTheWindowFromTheOldColorsInEveryApp",
                         "PortableActionWiringTests.testSettingsDownloadAndApplyCloudThemeAppliesStoredPalette")},
    "DocumentXPC": {"pattern": ("DocumentProcessTests.testWallpaperSVGAndGzipRenderThroughBothPrograms",
                           "DocumentProcessTests.testWallpaperPatternSlotsAreTintedAndMetadataMatchesTheirGeometry",
                           "DocumentProcessTests.testWallpaperRefusesMalformedWireAndUnsafeContentWithoutLosingTheHelper",
                           "DocumentProcessTests.testWallpaperClientRejectsInvalidInputsWithoutStartingAHelper",
                           "DocumentProcessTests.testWallpaperHasNoInProcessFallbackWhenTheHelperIsUnavailable")}
}

def pattern(items):
    return "|".join(re.escape(c.replace(".","/")) + ("$" if "." in c else "/") for c in sorted(items))

def test(label, names):
    results, errors, bad = {}, [], []
    command = ["xvfb-run","-a","-s","-screen 0 1600x1000x24","swift","test","--skip-build",*FLAGS]
    if names: command.extend(["--filter",pattern(names)])
    for iteration in range(6):
        cmd = command + (["--skip",pattern(results)] if iteration else [])
        code,lines = run(f"{label}-{iteration}",cmd)
        start = set()
        for line in lines:
            m = EVENT.match(line)
            if m:
                name, status = ".".join(m[1].split(".")[-2:]), m[2]
                if status == "started":
                    if name in results or name in start: bad.append("duplicate " + name)
                    start.add(name)
                else:
                    if name not in start: bad.append("unpaired " + name)
                    start.discard(name)
                    results[name] = status
            if ".swift:" in line and ": error: " in line: errors.append(line[:800])
        crash = bool(start) or any("unexpected signal code" in line or "exited with unexpected" in line for line in lines)
        if code != 0 or crash or any("✘ Test " in line for line in lines):
            bad.append(f"exit {code} at step {iteration}")
        if not start: break
        for name in sorted(start):
            results[name] = "interrupted"
            report(f"{name} interrupted. Retaining the failure and continuing with unexecuted tests.")
    for name in names:
        if not any(k == name or k.startswith(name+".") for k in results): bad.append("missing "+name)
    if not results: bad.append("zero XCTest cases")
    if PACKAGE == "FeatureScreensUI":
        if not any(k.startswith("WallpaperLibraryTests.") for k in results): bad.append("wallpaper library missing")
        if label == "all" and len(results) < 10: bad.append("incomplete FeatureScreensUI")
    if len(results) < {"WallpaperPreparedImagesTests":3, "PreparedChatThemesTests":4}.get(next(iter(names),""),0):
        bad.append("incomplete target")
    nonpass = {k:v for k,v in results.items() if v != "passed"}
    report(f"### {PACKAGE} / {label} / {SIDE} — {dict(collections.Counter(results.values()))}")
    for k,v in sorted(results.items()):
        if label != "all" or k in nonpass or k.startswith("WallpaperLibraryTests."):
            report(f"- {v} " + k)
    if bad: report("Process issues " + str(bad))
    data = dict(package=PACKAGE, side=SIDE, scope=label, source=os.environ["SOURCE"], cases=results, errors=errors,
                process=bad, diagnostic=(LOG / (PACKAGE+"-bridge.txt")).exists())
    (LOG / (PACKAGE+"-"+label+".json")).write_text(json.dumps(data,indent=2,sort_keys=True))
    return not (bad or nonpass)

if __name__ == "__main__":
    assert FULL == (PACKAGE not in ("LoomTelegramAPI","DocumentXPC"))
    build_tests()
    if PACKAGE == "FeatureScreensUI":
        out = PACKAGE_PATH / ".build"
        copies = {}
        for file in sorted((PACKAGE_PATH / "Sources/FeatureScreensUI/Loom").glob("*.loom")):
            if "wallpaper" not in file.name or ".test." in file.name: continue
            records = [str(x.relative_to(out)) for x in out.rglob(file.stem+".inputs") if x.is_file()]
            bins = [str(x.relative_to(out)) for x in out.rglob(file.stem+".loomb") if x.is_file()]
            packaged = [str(x.relative_to(out)) for x in out.rglob(file.name) if x.is_file() and n.digest(file) == n.digest(x)]
            copies[file.name] = dict(manifests=records,binaries=bins,sources=packaged,sha256=n.digest(file))
        print("Compiled wallpaper assets",copies)
        (LOG/"documents.json").write_text(json.dumps(copies,indent=2))
    clean = [test(label,names) for label,names in SELECTIONS[PACKAGE].items()]
    if not all(clean) or (LOG / (PACKAGE+"-bridge.txt")).exists():
        sys.exit(f"Review {PACKAGE} results")

