#!/usr/bin/env python3
"""Runs the package tests of one side on Linux; the probe files are added to the checkout of the runner only."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

CHECKS = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve()
SIDE = sys.argv[2]
TEMP = Path(os.environ["RUNNER_TEMP"])
PAGE = '''import code from "./qr.code.loom"

state result = nil

on make(matrix) {
    result = code.trace(code.modules(matrix), 200)
}

Spacer()
'''
SIDES = {
    "before": ("QrStudioUI", "QrProbe"), "after": ("SettingsUI", "QrProbe"),
    "plain": ("SettingsUI", ""), "wiring": ("AppWiring", ""),
    "official": ("SettingsUI", ""), "official-plain": ("SettingsUI", ""),
}
package, probe = SIDES[SIDE]
folder = ROOT / "packages" / package
if probe:
    source, tests, name = ("Sources/QrStudioUI", "Tests/QrStudioUITests", "Before") if SIDE == "before" else ("Sources/SettingsUI/QrStudioUI", "Tests/SettingsUIAccountResetTests/QrStudioUI", "After")
    shutil.copy(CHECKS / f"QrProbe{name}.swift", folder / source / "QrProbe.swift")
    (folder / tests / "QrProbeTests.swift").write_text((CHECKS / "QrProbeTests.swift").read_text().replace("PACKAGE", package))
    if SIDE == "after":
        (folder / "Sources/SettingsUI/Loom/qr.probe.loom").write_text(PAGE)

if SIDE == "before":
    manifest = folder / "Package.swift"
    text = manifest.read_text()
    lines = [l for l in text.splitlines(True) if "QrStudioModelTests" in l]
    assert len(lines) == 1, lines
    print("the runner's copy of the manifest leaves out:", lines[0].strip())
    manifest.write_text(text.replace(lines[0], ""))

if SIDE == "wiring":
    (folder / "Tests/AppWiringTests/StoriesWiringTests.swift").unlink()
    print("the runner's copy leaves out StoriesWiringTests.swift, which doesn't compile on 6c305f7e0 either")

env = dict(os.environ, QR_PROBE=str(TEMP / "pictures" / SIDE), LANG="C.UTF-8")
Path(env["QR_PROBE"]).mkdir(parents=True)
subprocess.run(["bash", str(ROOT / "rust/app/build.sh")], check=True, stdout=subprocess.DEVNULL, env=env)
if SIDE.startswith("official"):
    logs = TEMP / "logs"
    logs.mkdir(exist_ok=True)
else:
    sys.path.insert(0, str(ROOT / "packages/TelegramHost"))
    os.chdir(ROOT / "packages/TelegramHost")
    import build
    engine = TEMP / "engine"
    native = build.engine_library(engine, 4)
    native = native if native.is_dir() else native.parent
    window = build.window_library(4)
    window = window if window.is_dir() else window.parent
    env["TELEGRAM_RUST_STANDALONE"] = "1"
    env.update(build.variables(engine, window, native))
    env["LD_LIBRARY_PATH"] = ":".join([str(window), env["CLIENT_CALLS_LIBRARY"]])
print({k: env[k] for k in env if k.startswith(("TELEGRAM_", "LOOM_", "CLIENT_", "VOICE_"))}, flush=True)
logs = TEMP / "logs"
logs.mkdir(exist_ok=True)


def swift(name, *command):
    log = logs / f"{SIDE}-{name}.txt"
    with log.open("wb") as stream:
        code = subprocess.run(["xvfb-run", "-a", "swift", *command, "--manifest-cache", "none", "--package-path", str(folder)], stdout=stream, stderr=subprocess.STDOUT, env=env, cwd=ROOT).returncode
    lines = log.read_text(errors="replace").splitlines()
    wanted = [l for l in lines if "error:" in l or "Fatal error" in l or "Executed " in l or "undefined" in l]
    passed = [l for l in lines if "Test Case" in l and " passed (" in l and "Qr" in l]
    print(f"{SIDE} {name} QR tests passed: {len(passed)}", *passed, sep="\n")
    print(f"{SIDE} {name} {code}", *dict.fromkeys(l[:420] for l in wanted[:90]), *lines[-6:], sep="\n", flush=True)
    return code


def official(name, environment, *command):
    log = logs / f"official-{name}.txt"
    with log.open("wb") as stream:
        code = subprocess.run([sys.executable, "-B", *command], stdout=stream, stderr=subprocess.STDOUT, env=environment, cwd=ROOT).returncode
    lines = log.read_text(errors="replace").splitlines()
    print(f"official {name} {code}", *[l[:300] for l in lines if "error:" in l or "Executed " in l or "Qr" in l and "Test Case" in l and "passed" in l], *lines[-14:], sep="\n", flush=True)
    return code


if SIDE.startswith("official"):
    plain = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "CLIENT_", "LOOM_"))}
    bad = official("suites", plain, "tools/test-linux-parsers", "SettingsStateTests", "SettingsUIAccountResetTests")
    sys.exit(1 if bad else 0)
bad = 0
if SIDE in ("after", "wiring"):
    bad = swift("quick", "build", "--target", package, "-j", "4")
    if bad:
        sys.exit(1)
bad = swift("build", "build", "--build-tests", "-j", "4")
if not bad:
    if probe:
        bad |= swift("qr", "test", "--skip-build", "--filter", "QrStudio|QrProbe")
    if SIDE != "before":
        bad |= swift("all", "test", "--skip-build", *(["--skip", "QrProbe"] if probe else []))
subprocess.run(["df", "-h", "."])
sys.exit(1 if bad else 0)
