"""Verify the exact Swift pair, independent native binaries and the reused engine inputs."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
from types import SimpleNamespace
ROOT = Path(os.environ["GITHUB_WORKSPACE"])
p = SimpleNamespace(ROOT=ROOT, APP=ROOT/"app", LOG=ROOT/"logs", SIDE=os.environ["SIDE"])

BASE = "c69d2ddd55d2d8d70072d70850d8ccd5092f0489"
IOS = "d5a326079a3a64df6dc82495d5d7dfd6c0441492"
MODULE = "3424044f5e30f889be71d1c5f54e7dd8f7614a12"
INPUTS = {
    "core-xprojects": "af503ee779712f09dfebc8c0b41c754b8b857a43",
    "packages/ChatExportUI/Sources/ChatExport/Templates": "c6c2c92841e82979b9cc54724b806c32c0941e9d",
    "packages/Loom": "842783b3e6a5306b25054b5fd25bb4105b9f2f7d",
    "packages/PlatformServices": "b1ebb81f7b96395bfaa11823d9be74a176fbdde8",
    "packages/TelegramHost": "bc03f17b40b5ffb0eb31cb57586ccf674b2f71b7",
    "packages/WalletEngine": "b6aecdc9a7fb0d0987fd6a4707d0edb922bea8f3",
    "rust": "aea333cf88a6e8fe9078593d1645e5fa9f09090c",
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
    assert p.SIDE in ("before", "after")
    expected = BASE if p.SIDE == "before" else os.environ["CHANGE"]
    assert git("rev-parse", "HEAD") == expected == os.environ["SOURCE"]
    if p.SIDE == "after":
        assert git("cat-file", "-p", "HEAD").splitlines()[1] == "parent " + BASE
    assert os.environ["IOS"] == IOS
    assert git("rev-parse", "HEAD:packages/TelegramHost/build.py") == "4307b53e4dfec56d541b5995f952949a077fbbfa"
    assert git("rev-parse", "HEAD:submodules/telegram-ios") == MODULE
    assert git("-C", "packages/Loom", "rev-parse", "HEAD") == INPUTS["packages/Loom"]
    assert {path: git("rev-parse", "HEAD:" + path) for path in INPUTS} == INPUTS
    git("diff", "--exit-code", "--ignore-submodules=all", "HEAD")
    git("-C", "packages/Loom", "diff", "--exit-code", "HEAD")
    if os.environ["KIND"] == "full":
        assert git("-C", "submodules/telegram-ios", "rev-parse", "HEAD") == IOS
        assert (p.LOG / "native-inputs").read_text() == objects(INPUTS)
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
        os.replace(temp, target)
        proofs[component] = digest(target)
    (p.LOG / "proofs.json").write_text(json.dumps(proofs, sort_keys=True))
    print("Current app binaries verified", proofs)
    source()


if __name__ == "__main__":
    source()
    mode = sys.argv[1]
    if mode in TARGETS:
        pack(mode)
    elif mode in ("api", "full"):
        restore(mode == "full")
    elif mode == "verify":
        proof = p.LOG / "proofs.json"
        if proof.exists():
            recorded = json.loads(proof.read_text())
            for key, path in TARGETS.items():
                if key in recorded:
                    assert digest(path) == recorded[key]
            if "engine" in recorded:
                assert digest(p.ROOT / "native/libclient_native.a") == recorded["engine"]
                assert digest(p.APP / "core-xprojects/calls/build/x64/SHA256SUMS") == recorded["calls"]
            print("Native inputs unchanged through final test", recorded)
    else:
        sys.exit("Unexpected mode")

