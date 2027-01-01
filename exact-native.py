"""Verify the exact Swift pair, independent native binaries and the reused engine inputs."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
import packages as p

BASE = "8fa4fdabc25d1ef2292a876e1f501645c572439e"
CANDIDATE = "03e0b6949a5cdc0a855699cdb864cb0e85ae9a69"
IOS = "d5a326079a3a64df6dc82495d5d7dfd6c0441492"
MODULE = "3424044f5e30f889be71d1c5f54e7dd8f7614a12"
INPUTS = {
    "core-xprojects": "af503ee779712f09dfebc8c0b41c754b8b857a43",
    "packages/ChatExportUI/Sources/ChatExport/Templates": "c6c2c92841e82979b9cc54724b806c32c0941e9d",
    "packages/Loom": "c6934f6b14f3e3711f975a76b637554e4ca335e3",
    "packages/PlatformServices": "45834ba227207297955187823ce1971817b1cae2",
    "packages/TelegramHost": "e35bb0a53a1d04ba53c57342218b333a400faff8",
    "packages/WalletEngine": "b6aecdc9a7fb0d0987fd6a4707d0edb922bea8f3",
    "rust": "2b4682a690f3382fd97bcc12963eaed6f46682d5",
    "submodules": "e58044c89b2dbdf9f224e7ef0683d0f260524300",
    "third-party": "f33dd5359192a9d5d26764e53f7141ccbdae189f",
    "tools/engine": "b40e73ee56a8cbaced91ea9c697b27875a5da259",
}
EARLIER = {
    **INPUTS,
    "packages/Loom": "f63fe52e321081d8c5cd2e1e84c387d66ac38df7",
    "packages/PlatformServices": "d2daffb18c4416b00967e171a6327f8ae88bdec6",
    "packages/TelegramHost": "7ba9b8a7d30a6e6bde0887c5b04f63fa9100d7d2",
    "rust": "127d8684835007eef9c223451271c945adfe0b47",
}
BRIDGE = p.APP / "rust/app/build/libloom_bridge.a"
WINDOW = p.ROOT / "native/libloom_gpui.so"
TARGETS = {"bridge": BRIDGE, "renderer": WINDOW}
PLATFORM = p.LOG / "toolchain"


def git(*args):
    return sp.check_output(["git", *args], cwd=p.APP, text=True).strip()


def objects(mapping):
    rows = []
    for path, oid in sorted(mapping.items()):
        kind = "160000 commit" if path == "packages/Loom" else "040000 tree"
        rows.append(f"{kind} {oid}\t{path}\n")
    return "".join(rows) + "public ios " + IOS + "\n" + PLATFORM.read_text()


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def source():
    expected = BASE if p.SIDE == "before" else CANDIDATE
    assert git("rev-parse", "HEAD") == expected == os.environ["SOURCE"]
    if expected == CANDIDATE:
        assert git("cat-file", "-p", "HEAD").splitlines()[1] == "parent " + BASE
    assert os.environ["IOS"] == IOS
    assert git("rev-parse", "HEAD:submodules/telegram-ios") == MODULE
    assert git("-C", "packages/Loom", "rev-parse", "HEAD") == INPUTS["packages/Loom"]
    assert {path: git("rev-parse", "HEAD:" + path) for path in INPUTS} == INPUTS
    git("diff", "--exit-code", "--ignore-submodules=all", "HEAD")
    git("-C", "packages/Loom", "diff", "--exit-code", "HEAD")
    if os.environ["KIND"] == "full":
        assert git("-C", "submodules/telegram-ios", "rev-parse", "HEAD") == IOS
        assert (p.LOG / "native-inputs").read_text() == objects(INPUTS)
    if expected == CANDIDATE:
        directory = "packages/SettingsUI/Sources/SettingsUI/Loom/"
        assert git("rev-parse", "HEAD:" + directory + "qr.code.loom") == "b88ba26975b642af2ef224476c1aac4b3feb2177"
        assert git("rev-parse", "HEAD:" + directory + "qr.studio.loom") == "e45ba97734abe4dd03177f36d64cac6899b80902"
        assert git("rev-parse", "HEAD:" + directory + "qr.code.test.loom") == "821df7834643ea2cf5d08a832c800cb7d05760dc"
    (p.LOG / "verified-inputs.json").write_text(json.dumps(INPUTS, sort_keys=True))
    print("Verified", expected, INPUTS)


def pack(component):
    assert git("rev-parse", "HEAD") == BASE
    cache = p.ROOT / component
    cache.mkdir()
    target = TARGETS[component]
    if component == "renderer":
        sys.path.insert(0, str(p.APP / "packages/TelegramHost"))
        import build
        library = build.window_library(4)
        src = library / target.name if library.is_dir() else library
    else:
        folder = p.APP / "rust/app"
        sp.run(["cargo", "fetch", "--manifest-path", "Cargo.toml", "--locked"], cwd=folder, check=True)
        sp.run(["bash", "build.sh"], cwd=folder, env=dict(os.environ, CARGO_BUILD_JOBS="4"), check=True)
        src = target
    assert src.stat().st_size > 10000
    record = dict(component=component, sha256=digest(src), source=BASE, inputs=INPUTS, toolchain=PLATFORM.read_text())
    sp.run(["zstd", "-q", "-T2", "-3", str(src), "-o", str(cache / "binary.zst")], check=True)
    size = (cache / "binary.zst").stat().st_size
    assert size < 220 * 1024 * 1024
    (cache / "proof.json").write_text(json.dumps(record, sort_keys=True))
    print("Built", component, record["sha256"], size, "compressed bytes")


def restore(full):
    proofs = {}
    if full:
        native = p.ROOT / "native"
        assert (native / "inputs").read_text() == objects(EARLIER)
        proofs["engine"] = digest(native / "libclient_native.a")
        proofs["calls"] = digest(p.APP / "core-xprojects/calls/build/x64/SHA256SUMS")
    for component in (("bridge","renderer") if full else ("bridge",)):
        folder = p.ROOT / component
        proof = json.loads((folder / "proof.json").read_text())
        assert proof["source"] == BASE and proof["inputs"] == INPUTS and proof["component"] == component
        assert proof["toolchain"] == PLATFORM.read_text()
        target = TARGETS[component]
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = folder / target.name
        sp.run(["zstd", "-q", "-d", str(folder / "binary.zst"), "-o", str(temp)], check=True)
        assert digest(temp) == proof["sha256"]
        if target.exists():
            assert digest(target) != proof["sha256"]
        os.replace(temp, target)
        proofs[component] = digest(target)
    (p.LOG / "proofs.json").write_text(json.dumps(proofs, sort_keys=True))
    print("Current app binaries verified", proofs)
    source()


def resources():
    LOG, APP = p.LOG, p.APP
    DOCUMENTS = "packages/SettingsUI/Sources/SettingsUI/Loom/"
    root = APP / "packages/SettingsUI/.build"
    actual = {str(f.relative_to(root)): digest(f) for f in root.rglob("qr.*.loom*") if f.is_file()}
    (LOG / "compiled-documents.json").write_text(json.dumps(actual, indent=2))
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
        print("Current compiled QR source", name, checked[name], copies, current)
    (LOG / "compiled-inputs.json").write_text(json.dumps(inputs, indent=2))
    for entry in inputs:
        if entry["file"].endswith("/qr.studio.inputs"):
            used = {Path(source["path"]).stem: (source["size"], source["hash"]) for source in entry["sources"]}
            if used != checked:
                sys.exit("The QR screen did not consume both current source files")
    print("Both original documents verified in the final compiled screen", checked)


if __name__ == "__main__":
    source()
    mode = sys.argv[1]
    if mode in TARGETS:
        pack(mode)
    elif mode in ("api", "full"):
        restore(mode == "full")
    elif mode == "screen":
        resources()
    elif mode != "verify":
        sys.exit("Unexpected mode")
