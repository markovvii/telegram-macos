"""Python 3.11+. Never starts a client or writes into an existing installation.

On one GitHub-hosted Windows job for markovvii/telegram-macos:
  python -IBu DemoStudy.py fetch  # GH_TOKEN, actions:read, only after sample success
  python -IBu DemoStudy.py pack   # no token. Output: RUNNER_TEMP/demo30-output
Reuses PairHistory's earlier.zip if available. Only the small checks artifact
is needed from the previous release. Upload/download artifacts separately.

On an isolated Windows machine with the frozen CI artifact, its inner ZIP, or QA ZIP:
  python -IBu DemoStudy.py prepare OLD.zip delta.zip TRUSTED_DELTA_SHA256 NEW_DIR
Obtain the trusted digest separately from the verified CI run. This expands
only the sample's file list in a fresh directory. It does NOT disable networking.
"""
import contextlib
import hashlib
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile


REPO = "markovvii/telegram-macos"
API = f"repos/{REPO}/actions/"
NAME = "Telegram-windows-x86_64"
ZIP = NAME + ".zip"
EXE, DLL, INFO = "Telegram.exe", "loom_gpui.dll", "Info.plist"
SOURCE = "1ab8929f2a201db4b37409d8fddf9116258a576a"
LOOM = "1be4d1119016d35a259ba3063980c4d4f13bc825"
IOS = "4deeba4cc81a86e8358f359b431b8cfd9bd17845"
OLD, PROOF, SAMPLE = 52754095530, 52780390997, 52795847486
RUNS = {
    OLD: ("windows-test30", "2e64057544e7ac71af4c936c4e66d64d1ac5d722", "Telegram-x64-Release-30-Dec"),
    PROOF: ("bundle-keys30", "c7bfd2e112446f09d5ede1562ed485876ad35adb", "Portable-checks-30"),
    SAMPLE: ("sample-history", "b4abc2f372700158ede455878c1c046d43397d83", "Windows-offline-sample-only"),
}
OUTER = "1a8f8df5f97122acfb2346a4e1fac29aecec5e93946fd2ebe9ee771f8825270e"
CHECKS = "9970978575ce2e3efc2f8247ca15a8ea3c9de80bd88c016a090a65c7325a4bc0"
CATALOG = "6157cf5f1277dfccf5cefc3e5b15b048d9348ce4bdcae0ff05452304c3cbad0d"
ORIGINAL = "9863f2b5c3c980ffb98717c6343f6c48c4d7550e6187b061740551e56b56f5c2"
BASES = {ORIGINAL,
         "9e58d2066caaea6d95d5111364e1719cc619905c050e15248eaec28a7d09adf4",
         "9da3ff971944ecb941d597283f52abf11e6a6bb1b13884d023b8100929730272"}
RENDERER = "2041baa0fb0ce2e959ffa4a8030086e95e68cbf3b4a0134b82a6264dbf1d07e5"
HASH = re.compile("[0-9a-f]{64}")


def require(test, code):
    if not test:
        raise RuntimeError(code)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate_path(name):
    reserved = getattr(ntpath, "isreserved", lambda s: PureWindowsPath(s).is_reserved())
    require(not re.search(r'[\\:*?"<>|\x00-\x1f]', name)
            and all(s and s.rstrip(". ") == s and not reserved(s) for s in name.split("/")), "path")


def entries(z):
    records = z.infolist()
    require(0 < len(records) <= 50000 and sum(e.file_size for e in records) < 4 << 30, "bounds")
    seen = set()
    files = {}
    for e in records:
        n = e.filename.removesuffix("/")
        validate_path(n)
        require(e.orig_filename == e.filename and n.casefold() not in seen and not (e.flag_bits & 1)
                and not stat.S_ISLNK(e.external_attr >> 16), "entry")
        seen.add(n.casefold())
        if not e.is_dir():
            files[n] = e
    return files


def small(z, name, limit=16384):
    require(z.getinfo(name).file_size <= limit, "metadataSize")
    return z.read(name)


def runner():
    env = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
           "RUNNER_OS": "Windows", "RUNNER_ARCH": "X64", "GITHUB_REPOSITORY": REPO}
    require(sys.platform == "win32" and all(os.getenv(k) == v for k, v in env.items()), "runner")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    require(temp.is_dir() and temp.name.casefold() == "_temp", "temp")
    return temp


def metadata(run):
    def get(suffix):
        return json.loads(subprocess.check_output(
            ["gh", "api", API + f"runs/{run}" + suffix], timeout=60))
    slug, commit, name = RUNS[run]
    r = get("")
    require(r["id"] == run and r["head_sha"] == commit and r["status"] == "completed"
            and r["conclusion"] == "success" and r["event"] == "push"
            and r["head_repository"]["full_name"] == r["repository"]["full_name"] == REPO
            and r["head_branch"] == "codex/qa28-" + slug
            and r["path"] == f".github/workflows/{slug}.yml", "runNotReady")
    a, = [a for a in get("/artifacts")["artifacts"] if a["name"] == name]
    require(a["workflow_run"]["id"] == run and a["workflow_run"]["head_sha"] == commit
            and type(a["id"]) is int and 0 < a["size_in_bytes"] < 1 << 30
            and re.fullmatch("sha256:[0-9a-f]{64}", a["digest"]), "artifact")
    return a


def fetch(temp):
    require(os.getenv("GH_TOKEN"), "readToken")
    sample = metadata(SAMPLE)
    proof = metadata(PROOF)
    require(metadata(OLD)["digest"] == "sha256:" + OUTER and
            proof["digest"] == "sha256:" + CHECKS and proof["size_in_bytes"] < 1 << 20, "baseline")
    base = temp / "demo30-input"
    base.mkdir()
    existing = temp / "pair-input" / "earlier.zip"
    for item, name in [(proof, "checks.zip"), (sample, "sample.zip")]:
        target = base / name
        if item is sample and existing.is_file():
            os.link(existing, target)
        else:
            require(not item["expired"], "expired")
            with target.open("xb") as out:
                subprocess.run(["gh", "api", API + f"artifacts/{item['id']}/zip"],
                               stdout=out, check=True, timeout=600)
        require(target.stat().st_size == item["size_in_bytes"]
                and "sha256:" + sha(target) == item["digest"], "outerDigest")
    (base / "receipt.json").write_text(json.dumps({
        "id": sample["id"], "sha": sample["digest"][7:], "run": SAMPLE}), encoding="ascii")
    print("Verified sample", sample["id"], sample["digest"], "reused", existing.is_file())


def old_catalog(path):
    require(sha(path) == CHECKS, "proofDigest")
    with zipfile.ZipFile(path) as z:
        entries(z)
        receipt = json.loads(small(z, "verified.json"))
        raw = small(z, "files.json", 1 << 20)
    require(hashlib.sha256(raw).hexdigest() == CATALOG, "catalogDigest")
    files = json.loads(raw)
    require(receipt["workflow"] == str(PROOF) and receipt["original"][0] == ORIGINAL + "  " + ZIP
            and receipt["package"] in BASES and receipt["total"] == len(files) == 3880
            and files[EXE] == receipt["exe"] and files[DLL] == RENDERER, "proof")
    return files


def unpack_sample(path, receipt, raw):
    require(receipt["run"] == SAMPLE and sha(path) == receipt["sha"], "sampleDigest")
    with zipfile.ZipFile(path) as z:
        require(set(entries(z)) == {ZIP, "SHA256SUMS", "revisions", "driver.patch"}, "sampleFiles")
        rev = small(z, "revisions").decode("ascii").splitlines()
        require(rev == ["SOURCE " + SOURCE, "LOOM " + LOOM, "IOS " + IOS, "SAMPLE 1"], "revisions")
        patch = small(z, "driver.patch").decode("ascii").splitlines()
        script = "tools/package-app/package.py"
        line = 'run(sys.executable, "-B", self.script, "--configuration", configuration, "--engine", engine, *jobs)'
        changes = [x[0] + x[1:].strip() for x in patch if x.startswith(("+", "-"))
                   and not x.startswith(("+++ ", "--- "))]
        require([x for x in patch if x.startswith("diff --git ")] == [f"diff --git a/{script} b/{script}"]
                and changes == ["-" + line, "+" + line.replace("self.script,", 'self.script, "--sample-account",')]
                and not any(x.startswith(("new file ", "deleted file ", "rename ", "old mode ", "new mode "))
                            for x in patch), "sampleDriver")
        with z.open(ZIP) as src, raw.open("xb") as out:
            shutil.copyfileobj(src, out, 1 << 20)
        digest = sha(raw)
        require(small(z, "SHA256SUMS").decode("ascii").splitlines() == [digest + "  " + ZIP], "innerDigest")
    return digest


def verify_pe(z, name):
    with z.open(name) as f:
        header = f.read(2048)
    offset, = struct.unpack_from("<I", header, 60)
    require(header[:2] == b"MZ" and header[offset:offset+6] == b"PE\0\0\x64\x86", "x64")


def pack_zip(raw, old, dest, receipt, package):
    prefix = NAME + "/"
    delta = dest / "delta.zip"
    hashes, updates = {}, []
    with zipfile.ZipFile(raw) as z, zipfile.ZipFile(delta, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as out:
        records = entries(z)
        require(all(n.startswith(prefix) for n in records), "root")
        for n in (EXE, DLL):
            verify_pe(z, prefix + n)
        require("DataFolder" not in plistlib.loads(small(z, prefix + INFO, 1 << 20)), "productionProfile")
        for n, e in sorted(records.items()):
            rel = n[len(prefix):]
            with z.open(e) as f:
                h = hashlib.file_digest(f, "sha256").hexdigest()
            hashes[rel] = h
            if old.get(rel) == h:
                continue
            with z.open(e) as f, out.open(n, "w") as w:
                shutil.copyfileobj(f, w, 1 << 20)
            updates.append(dict(path=rel, sha256=h, before=old.get(rel), bytes=e.file_size,
                                compressed=out.getinfo(n).compress_size))
        require(EXE in hashes and hashes[EXE] != old[EXE], "productionExecutable")
        summary = dict(source=SOURCE, loom=LOOM, ios=IOS, sample=receipt, sampleZip=package,
                       baseRun=OLD, proofRun=PROOF, baseZip=ORIGINAL, catalog=CATALOG,
                       renderer=hashes[DLL], originalRenderer=old[DLL], exactRenderer=hashes[DLL] == old[DLL],
                       total=len(hashes), reused=len(hashes)-len(updates), removed=sorted(old.keys()-hashes.keys()),
                       changes=updates)
        with out.open("demo.json", "w") as f:
            f.write(json.dumps(dict(summary=summary, files=hashes), sort_keys=True).encode("ascii"))
    with zipfile.ZipFile(delta) as z:
        require(set(entries(z)) == {"demo.json"} | {prefix + u["path"] for u in updates}, "deltaSet")
        require(json.loads(z.read("demo.json"))["files"] == hashes, "deltaCatalog")
        for u in updates:
            with z.open(prefix + u["path"]) as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == u["sha256"], "deltaFile")
    summary.update(deltaSha256=sha(delta), deltaBytes=delta.stat().st_size)
    (dest / "summary.json").write_text(json.dumps(summary, indent=2), encoding="ascii")
    (dest / "SHA256SUMS").write_text(summary["deltaSha256"] + "  delta.zip\n", encoding="ascii")
    print("Reused", summary["reused"], "changed", len(updates), "removed", len(summary["removed"]),
          "identical renderer", summary["exactRenderer"], "delta bytes", summary["deltaBytes"])
    print("delta.zip SHA256", summary["deltaSha256"])
    return summary


def pack(temp):
    require(not os.getenv("GH_TOKEN") and not os.getenv("GITHUB_TOKEN"), "tokenScope")
    base = temp / "demo30-input"
    old = old_catalog(base / "checks.zip")
    receipt = json.loads((base / "receipt.json").read_bytes())
    dest = temp / "demo30-output"
    require(not dest.exists(), "newOutput")
    with tempfile.TemporaryDirectory(dir=temp) as tmp:
        raw = Path(tmp) / ZIP
        digest = unpack_sample(base / "sample.zip", receipt, raw)
        out = Path(tmp) / "ready"
        out.mkdir()
        pack_zip(raw, old, out, receipt, digest)
        out.rename(dest)


@contextlib.contextmanager
def release(original, work):
    digest = sha(original)
    if digest in BASES:
        with zipfile.ZipFile(original) as base:
            yield base
        return
    require(digest == OUTER, "knownBaseZip")
    # Keep one local copy of the inner ZIP only for the duration of preparation.
    # Never extract the installer or seek backwards through an outer deflate stream.
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        inner = Path(tmp) / ZIP
        with zipfile.ZipFile(original) as outer:
            require(ZIP in entries(outer), "nestedArchive")
            with outer.open(ZIP) as f, inner.open("xb") as out:
                shutil.copyfileobj(f, out, 1 << 20)
        require(sha(inner) == ORIGINAL, "nestedDigest")
        with zipfile.ZipFile(inner) as base:
            yield base


def prepare(original, delta, expected, target):
    require(HASH.fullmatch(expected) and sha(delta) == expected, "trustedDigest")
    require(not os.path.lexists(target) and target.parent.is_dir(), "newTarget")
    with release(original, target.parent) as base, zipfile.ZipFile(delta) as patch:
        basefiles, patchfiles = entries(base), entries(patch)
        plan = json.loads(small(patch, "demo.json", 16 << 20))
        h, s = plan["files"], plan["summary"]
        require(s["baseRun"] == OLD and s["catalog"] == CATALOG and s["sample"]["run"] == SAMPLE
                and s["source"] == SOURCE and s["loom"] == LOOM and s["ios"] == IOS
                and s["total"] == len(h) == len({n.casefold() for n in h}) and h[DLL] == s["renderer"]
                and s["exactRenderer"] == (h[DLL] == RENDERER), "plan")
        prefix = NAME + "/"
        provided = {prefix + u["path"] for u in s["changes"]}
        require(set(patchfiles) == provided | {"demo.json"} and prefix + EXE in provided
                and INFO in h and provided <= {prefix + n for n in h}, "overlay")
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            root = Path(tmp) / "demo"
            app = root / NAME
            for name, digest in h.items():
                validate_path(name)
                key = prefix + name
                src = patch if key in provided else base
                require(key in provided or key in basefiles, "missingBaseFile")
                path = app / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with src.open(key) as data, path.open("xb") as out:
                    shutil.copyfileobj(data, out, 1 << 20)
                require(sha(path) == digest, "outputDigest")
            require("DataFolder" not in plistlib.loads((app / INFO).read_bytes()), "profile")
            (root / "fixtures").mkdir()
            require(not os.path.lexists(target), "targetExists")
            root.rename(target)
    print("Verified", len(h), "files. Nothing launched. Exact original renderer:", s["exactRenderer"])


def main(args):
    require(sys.version_info >= (3, 11) and sys.platform == "win32", "windowsPython311")
    if args == ["fetch"]:
        fetch(runner())
    elif args == ["pack"]:
        pack(runner())
    elif len(args) == 5 and args[0] == "prepare":
        prepare(Path(args[1]), Path(args[2]), args[3].lower(), Path(args[4]).absolute())
    else:
        raise RuntimeError("usage")


if __name__ == "__main__":
    main(sys.argv[1:])
