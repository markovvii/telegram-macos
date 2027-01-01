"""Use only fixed revisions for the QR test overlay or the release renderer."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import qr_native as q

BASE = "b533820b88942f4664c6cf4b726907c47c4067be"
RELEASE = "0b95bc817d8a0304233e7342e069c9abd004ead7"
TARGET = os.environ["TARGET"]
TESTS = "packages/SettingsUI/Tests/SettingsUIAccountResetTests/QrStudio"
DOCUMENTS = "packages/SettingsUI/Sources/SettingsUI/Loom/"
OLD_RUST = "127d8684835007eef9c223451271c945adfe0b47"
NEW_RUST = "79f66a22c664941e0431c633e1f295e15566acb0"
LOG = q.ROOT / "logs"
NATIVE = q.ROOT / "native"
APP = q.ROOT / "app"
RUST = APP / "rust/app"


def check(ref):
    q.git("fetch", "--quiet", "--no-tags", "--depth=1", "origin", ref)
    if q.git("rev-parse", "FETCH_HEAD") != ref:
        sys.exit("Unexpected source revision")


def rendered_files():
    report = {}
    root = APP / "packages/SettingsUI/.build"
    for file in root.rglob("qr.*.loom*"):
        if file.is_file():
            report[str(file.relative_to(root))] = hashlib.sha256(file.read_bytes()).hexdigest()
    return report


def overlay():
    if q.git("rev-parse", "HEAD") != BASE:
        sys.exit("Unexpected original checkout")
    check(TARGET)
    different = q.git("diff", "--name-only", BASE, TARGET, "--", "packages/SettingsUI", "packages/AppWiring").splitlines()
    expected = json.loads(os.environ["OVERLAY"])
    if sorted(expected) != sorted(different):
        sys.exit("The target modifies the packages outside the pinned test and page files")
    if any(not (path.startswith(DOCUMENTS + "qr.") and path.endswith(".loom")
                or path.startswith(TESTS + "/") and path.endswith(".swift")) for path in different):
        sys.exit("Unexpected overlay path")
    source_scan = sp.run(["git", "grep", "-l", "-F", "-e", "QrStudioUI", TARGET, "--"], cwd=APP, stdout=sp.PIPE)
    paths = q.git("ls-tree", "-r", "--name-only", TARGET, "--").splitlines()
    if source_scan.returncode != 1 or source_scan.stdout or any("QrStudioUI" in path for path in paths):
        sys.exit("Previous package name found or incomplete scan of the target revision")
    original_assets = rendered_files()
    if different:
        q.git("restore", "--worktree", "--source", TARGET, "--", *different)
    for path in different:
        if q.git("hash-object", "--", path) != expected[path] or q.git("rev-parse", TARGET + ":" + path) != expected[path]:
            sys.exit("Unexpected overlay blob for " + path)
    q.git("diff", "--exit-code", TARGET, "--", "packages/SettingsUI", "packages/AppWiring")
    evidence = dict(base=BASE, overlay_revision=TARGET, files=expected, prior_assets=original_assets, grep_exit=source_scan.returncode, paths=len(paths))
    (LOG / "diagnostic-overlay.json").write_text(json.dumps(evidence, indent=2))
    print("Both packages match the target. Rust and other dependencies remain those of the verification base.", TARGET, expected)


def resources():
    history = json.loads((LOG / "diagnostic-overlay.json").read_text())
    actual = rendered_files()
    (LOG / "compiled-documents.json").write_text(json.dumps(actual, indent=2))
    old = history["prior_assets"]
    root = APP / "packages/SettingsUI/.build"
    inputs = []
    checked = {}
    for name in ("qr.studio", "qr.code"):
        source = APP / (DOCUMENTS + name + ".loom")
        content = source.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        copies = {k: v for k, v in actual.items() if k.endswith("/" + name + ".loom")}
        if not copies or set(copies.values()) != {digest}:
            sys.exit("Missing or stale packaged source for " + name)
        expected = 0xcbf29ce484222325
        for byte in content:
            expected = ((expected ^ byte) * 0x100000001b3) & ((1 << 64) - 1)
        checked[name] = (len(content), format(expected, 'x'))
        records = list(root.rglob(name + ".inputs"))
        if not records:
            sys.exit("Missing Loom compiler manifest for " + name)
        for record in records:
            data = json.loads(record.read_text())
            matched = [item for item in data["inputs"] if Path(item["path"]).name == source.name]
            if not matched or not all((entry["size"], entry["hash"]) == checked[name] for entry in matched):
                sys.exit("The Loom compiler input is stale for " + name)
            inputs.append(dict(file=str(record.relative_to(root)), module=data["module"],
                               sources=[entry for entry in data["inputs"] if Path(entry["path"]).name in ("qr.code.loom", "qr.studio.loom")]))
        # The compiler emits only a manifest for a module, and a binary for its importing screen.
        suffix = "/" + name + ".loomb"
        current = {k: v for k, v in actual.items() if k.endswith(suffix)}
        modules = {json.loads(record.read_text())["module"] for record in records}
        if modules == {True} and name == "qr.code":
            if current:
                sys.exit("A module unexpectedly retained a screen binary")
        elif modules != {False} or not current:
            sys.exit("No compiled screen was produced for " + name)
        if DOCUMENTS + name + ".loom" in history["files"]:
            previous = {v for k, v in old.items() if k.endswith(suffix)}
            if previous & set(current.values()):
                sys.exit("Old binary remains after a page source update for " + name)
        print("Current compiled QR source", name, checked[name], copies, current)
    (LOG / "compiled-inputs.json").write_text(json.dumps(inputs, indent=2))
    for entry in inputs:
        if entry["file"].endswith("/qr.studio.inputs"):
            used = {Path(source["path"]).stem: (source["size"], source["hash"]) for source in entry["sources"]}
            if used != checked:
                sys.exit("The QR screen did not consume both current source files")
    print("Both original documents verified in the final compiled screen", checked)

def exact():
    if q.git("rev-parse", "HEAD") != TARGET:
        sys.exit("Unexpected Telegram revision")
    check(RELEASE)
    q.git("diff", "--exit-code", RELEASE, TARGET, "--", "rust", "packages/Loom", "packages/TelegramHost",
          "core-xprojects", "submodules", "third-party", "packages/PlatformServices", "packages/WalletEngine", "tools/engine")
    if (q.git("rev-parse", "HEAD:rust") != NEW_RUST or q.git("rev-parse", "HEAD:packages/PlatformServices") != q.NEW_TREE
            or q.git("rev-parse", "HEAD:submodules/telegram-ios") != q.IOS_GITLINK
            or q.git("-C", "submodules/telegram-ios", "rev-parse", "HEAD") != os.environ["IOS"]
            or q.git("-C", "packages/Loom", "rev-parse", "HEAD") != os.environ["LOOM"]):
        sys.exit("Unexpected native sources")
    previous, actual = (NATIVE / "inputs").read_bytes(), (LOG / "native-inputs").read_bytes()
    def row(oid):
        return f"040000 tree {oid}\trust\n".encode()
    if previous.count(row(OLD_RUST)) != 1 or actual.count(row(NEW_RUST)) != 1:
        sys.exit("Missing Rust tree in build inputs")
    q.match_inputs(previous, actual.replace(row(NEW_RUST), row(OLD_RUST)))
    # Only the engine and calls are inherited. Both native libraries that contain app Rust are replaced.
    lib = NATIVE / "libloom_gpui.so"
    archive = q.ROOT / "release-renderer/after.tar.zst"
    with lib.open("wb") as out:
        sp.run(["tar", "--zstd", "-xOf", str(archive), "./libloom_gpui.so"], stdout=out, check=True)
    if lib.open("rb").read(4) != b"\x7fELF":
        sys.exit("Missing Linux renderer")
    sp.run(["cargo", "fetch", "--manifest-path", "Cargo.toml", "--locked"], cwd=RUST, check=True)
    sp.run(["bash", "build.sh"], cwd=RUST, env=dict(os.environ, CARGO_BUILD_JOBS="4"), check=True)
    hashes = sp.check_output(["sha256sum", "native/libloom_gpui.so", "app/rust/app/build/libloom_bridge.a",
                             "native/libclient_native.a"], cwd=q.ROOT, text=True)
    (LOG / "native-updated-sha256").write_text(hashes)
    (LOG / "native-revisions.json").write_text(json.dumps(dict(gpui=RELEASE, rust=NEW_RUST,
            bridge=TARGET, engine=os.environ["NATIVE_RUN"], ios=os.environ["IOS"]), indent=2))
    q.git("diff", "--exit-code", "--ignore-submodules=all", "HEAD")
    print(hashes)


if __name__ == "__main__":
    if sys.argv[1:] == ["overlay"]:
        overlay()
    elif sys.argv[1:] == ["resources"]:
        resources()
    elif sys.argv[1:] == ["exact"]:
        exact()
    else:
        sys.exit("Expected overlay or exact")
