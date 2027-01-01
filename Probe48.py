#!/usr/bin/env python3
"""Compare the QR renderers in a pair of disposable CI checkouts. No edits to tracked sources."""
from pathlib import Path
import os, subprocess as sp, sys

HERE = Path(__file__).resolve().parent
PAGE = '''import code from "./qr.code.loom"

state result = nil

on make(matrix) {
    result = code.trace(code.modules(matrix), 200)
}

Spacer()
'''


def prepare(root, side):
    assert side in ("before", "after")
    moved = side == "after"
    package = "SettingsUI" if moved else "QrStudioUI"
    folder = root / "packages" / package
    sourcebase = folder / "Sources" / package
    testsbase = folder / "Tests" / ("SettingsUIAccountResetTests" if moved else "QrStudioUITests")
    suffix = "QrStudio" if (sourcebase / "QrStudio").is_dir() else "QrStudioUI"
    source, tests = (sourcebase/suffix, testsbase/suffix) if moved else (sourcebase, testsbase)
    assert (source/"QrStudioExportRenderer.swift").is_file() and (tests/"QrStudioCardPictureTests.swift").is_file()
    actions = [(source/"QrProbe.swift", (HERE / f"QrProbe{side.title()}.swift").read_text()),
               (tests/"QrProbeTests.swift", (HERE/"QrProbeTests.swift").read_text().replace("PACKAGE", package))]
    if moved:
        assert (sourcebase/"Loom/qr.code.loom").is_file()
        actions.append((sourcebase/"Loom/qr.probe.loom", PAGE))
    for path, data in actions:
        with path.open("x") as stream:
            stream.write(data)
        print("Added", path.relative_to(root))
    return folder


def render():
    root = Path(os.environ["GITHUB_WORKSPACE"])
    app = root / "app"
    side = os.environ["SIDE"]
    folder = prepare(app, side)
    output = root / "pictures" / side
    output.mkdir(parents=True)
    env = dict(os.environ, QR_PROBE=str(output), LANG="C.UTF-8", TELEGRAM_RUST_STANDALONE="1")
    engine = Path(os.environ["RUNNER_TEMP"]) / "engine"
    native = root / "native"
    host = app / "packages/TelegramHost"
    os.chdir(host)
    sys.path.insert(0, str(host))
    import build
    env.update(build.variables(engine, native, native))
    env["LD_LIBRARY_PATH"] = os.pathsep.join([str(native), env["CLIENT_CALLS_LIBRARY"]])
    for library in (native/"libloom_gpui.so", native/"libclient_native.a", app/"rust/app/build/libloom_bridge.a"):
        assert library.is_file(), library
    sp.run(["git","diff","--ignore-submodules=all","--exit-code","HEAD","--",str(folder.relative_to(app))], cwd=app, check=True)
    flags = ["--manifest-cache", "none", "--package-path", str(folder), "-j", "4"]
    # Model tests of the old target need the Rust bridge at link time. Keep all suites in the manifest.
    if side == "before":
        flags += ["-Xlinker", "-L"+str(app/"rust/app/build"), "-Xlinker", "-lloom_bridge"]
    path = root / "logs" / "exports.log"
    command = ["xvfb-run", "-a", "swift", "test", "--filter", "QrProbeTests.testExports", *flags]
    with path.open("wb") as stream:
        status = sp.run(command, env=env, cwd=app, stdout=stream, stderr=sp.STDOUT).returncode
    lines = path.read_text(errors="replace").splitlines()
    print("\n".join([l[:350] for l in lines if "error:" in l or "undefined reference" in l][:25] + lines[-16:]))
    assert status == 0 and any("QrProbeTests.testExports" in line and " passed " in line for line in lines)
    assert len(list(output.glob("*.raw"))) == 48
    assert len(set((output / "links.txt").read_text().splitlines())) == 4


if __name__ == "__main__":
    render()
