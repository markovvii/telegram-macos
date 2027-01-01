"""Check the same two page tests and placement inputs with stock Loom tools."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import sys
import tempfile

ROOT = Path.cwd()
LOG = ROOT.parent / "logs"
MODE, SIDE = sys.argv[1:]
REV = os.environ["BASE" if SIDE == "before" else "CHANGE"]
PACKAGE = "QrStudioUI" if SIDE == "before" else "SettingsUI"
DOC = ROOT / "packages" / PACKAGE / "Sources" / PACKAGE / "Loom"
TEST = DOC / "qr.username.test.loom"
BUILD = ROOT / "packages/LoomTelegram/.build/devtools"
EXPORTED = LOG if MODE == "linux" else ROOT.parent / "profiles" / ("username-profile-" + SIDE)
PROFILE = EXPORTED / "profile"
FOLDER = LOG if MODE == "linux" else LOG / SIDE
EXPECTED = {
    "qr.username.loom": "e6a6127291a8acf7afffc7aee2593889e5aa90b7",
    "qr.username.place.loom": "1ef7bb47fdb01e366def468032e576aaa5c85d06",
    "qr.username.test.loom": "b12f183ee75808656b1c0447a139e3bb0780a741",
}


def git(*args):
    return sp.check_output(["git", *args], text=True).strip()


def report(line):
    print(line)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(line, file=summary)


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def manifest(source):
    assert (source / "profile.json").is_file()
    assert not any(path.is_symlink() for path in source.rglob("*"))
    return {path.relative_to(source).as_posix(): digest(path) for path in sorted(source.rglob("*")) if path.is_file()}


def checked():
    assert SIDE in ("before", "after") and MODE in ("linux", "fixed", "native")
    assert git("rev-parse", "HEAD") == REV
    assert git("rev-parse", "HEAD:packages/Loom") == os.environ["LOOM"]
    assert git("-C", "packages/Loom", "rev-parse", "HEAD") == os.environ["LOOM"]
    assert (sys.platform == "darwin") == (MODE != "linux")
    git("diff", "--exit-code", "HEAD")
    git("-C", "packages/Loom", "diff", "--exit-code", "HEAD")
    for name, blob in EXPECTED.items():
        path = (DOC / name).relative_to(ROOT)
        assert git("rev-parse", "HEAD:" + str(path)) == git("hash-object", str(path)) == blob
    FOLDER.mkdir(parents=True, exist_ok=True)
    (FOLDER / "revision").write_text(REV + "\n")
    assert (EXPORTED / "revision").read_text().strip() == REV
    assert (EXPORTED / "loom").read_text().strip() == os.environ["LOOM"]


def run(argv, suffix):
    file = FOLDER / (MODE + suffix)
    print("Running", *argv)
    with file.with_suffix(".stderr").open("wb") as stream:
        cmd = sp.run(argv, stdout=sp.PIPE, stderr=stream, env=dict(os.environ, LOOM_DEVELOPER_CLI="1"))
    file.with_suffix(".json").write_bytes(cmd.stdout)
    diagnostics = file.with_suffix(".stderr").read_text(errors="replace")
    if diagnostics:
        print(diagnostics[-2800:])
    if MODE == "native" and "7×16 pt" in diagnostics:
        raise RuntimeError("The host did not enable native font measurements")
    value = json.loads(cmd.stdout)
    if value.get("error"):
        raise ValueError(value["error"])
    if cmd.returncode not in (0, 1) or value["ok"] != (cmd.returncode == 0):
        raise ValueError("Unexpected exit status " + str(cmd.returncode))
    return value


def validate(data):
    names = re.findall(r'^test\s+"([^"]+)"', TEST.read_text(), re.M)
    actual = {test["name"]: test.get("error") for test in data["tests"]}
    assert len(names) == len(data["tests"]) == len(actual) == 2 and set(names) == set(actual)
    assert data["passed"] + data["failed"] == 2
    assert data["failed"] == sum(value is not None for value in actual.values())
    assert data["ok"] == (data["failed"] == 0)
    return actual


def journal(program, options):
    args = [json.loads(a) for a in re.findall(r'handle\("place", args: (\[[^\n]*\])\)', TEST.read_text())]
    assert len(args) == 4
    actions = [{"handle": {"name": "place", "args": arg}} for arg in args]
    output = FOLDER / (MODE + "-journal.json")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as folder:
        # Only the supplemental replay has a JSON mock. Both .loom files are byte-for-byte copies.
        page = Path(folder) / "qr.username.loom"
        for name in EXPECTED:
            if ".test." not in name:
                shutil.copyfile(DOC / name, page.parent / name)
        page.with_suffix(".mock.json").write_text(json.dumps({"actions": actions}))
        recorded = run([program, "run", page, "--journal", output, *options], "-replay")
    if not recorded["ok"] or recorded["errors"]:
        raise RuntimeError("Failed to replay original placements")
    entries = json.loads(output.read_text())["entries"]
    values = [entry["value"] for entry in entries if entry["kind"] == "state" and entry["name"] == "result" and isinstance(entry["value"], dict)]
    (FOLDER / (MODE + "-metrics.json")).write_text(json.dumps(values, indent=2, sort_keys=True))
    for value in values:
        print("Placement", value)
    if len(values) != 4:
        raise RuntimeError("The journal did not report all four placements")
    report("- " + MODE + " sizes " + str([v["size"] for v in values]) + ", first height " + str(values[0]["height"])
           + ", y " + str(values[0]["y"]) + ", baseline origin " + str(values[0]["origin"]))
    return values


def main():
    checked()
    report("### " + SIDE + " / " + MODE + " / " + REV[:10])
    options = ["--json", "--repo", ROOT, "--profile", PROFILE]
    if MODE == "linux":
        result = run(["bash", "tools/loom/loom", "test", "qr.username", "--json"], "")
        program = Path(json.loads((BUILD / "compiler.key").read_text())[2])
        assert program.name == "loomc"
        source, = BUILD.glob("profile-*")
        checks = manifest(source)
        shutil.copytree(source, PROFILE)
        (FOLDER / "manifest.json").write_text(json.dumps(checks, indent=2, sort_keys=True))
    else:
        checks = json.loads((EXPORTED / "manifest.json").read_text())
        assert manifest(PROFILE) == checks
        program = Path(os.environ["RUNNER_TEMP"]) / "desktop/release" / ("loom-tools" if MODE == "native" else "loomc")
        result = run([program, "test", "qr.username", *options], "")
    assert manifest(PROFILE) == checks
    report("- Binary " + program.name + " SHA256 " + digest(program))
    report("- Verified " + str(len(checks)) + " exported files, profile.json SHA256 " + checks["profile.json"])
    actual = validate(result)
    report(f"- {result['passed']} passed, {result['failed']} failed")
    for label, message in actual.items():
        if message is not None:
            report("- " + label + " — " + message)
    measurements = journal(program, options)
    assert manifest(PROFILE) == checks
    checked()
    if MODE == "native":
        if not result["ok"]:
            sys.exit("A native page test failed")
    elif MODE == "fixed":
        original = validate(json.loads((EXPORTED / "linux.json").read_text()))
        assert actual == original, "The same fixed runner produced different results"
        assert measurements == json.loads((EXPORTED / "linux-metrics.json").read_text()), "Fixed metrics differ across hosts"
    elif result["failed"] != 2:
        sys.exit("Linux no longer reproduces both original failures")


if __name__ == "__main__":
    main()
