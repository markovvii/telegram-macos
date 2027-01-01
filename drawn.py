"""Run all final studio tests and inspect transformed positions separately."""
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
MODE = "native"
assert sys.platform == "darwin"
REV = os.environ["SOURCE"]
DOC = ROOT / "packages/SettingsUI/Sources/SettingsUI/Loom"
BUILD = ROOT / "packages/LoomTelegram/.build/devtools"
EXPORTED = LOG if MODE == "linux" else ROOT.parent / "exported"
PROFILE = EXPORTED / "profile"
FOLDER = LOG
EXPECTED = {
    "qr.username.loom": "e6a6127291a8acf7afffc7aee2593889e5aa90b7",
    "qr.username.place.loom": "1ef7bb47fdb01e366def468032e576aaa5c85d06",
    "qr.username.test.loom": "b12f183ee75808656b1c0447a139e3bb0780a741",
    "qr.studio.loom": "e45ba97734abe4dd03177f36d64cac6899b80902",
    "qr.studio.test.loom": "11caab77546575aa23a1c852ee515b20885fe749",
    "qr.studio.mock.json": "8b45b4a8208053de33417ab2aeddeeebd95172a5",
    "qr.motion.loom": "556c291da9d9e2f3acdf0c0e3b155f8fa884232b",
    "qr.motion.test.loom": "fbccdce370faf5f2e1417c9d48cc9c1a9082bde7",
}
COUNTS = {"qr.studio": 33, "qr.motion": 3, "qr.username": 2}
GIFTS = "without gifts the whole button is in the panel and a low window scrolls to it"
CENTER = "the code has room on both sides and the name fits the card"
WRAP = "the sticker groups keep their phase when the clock wraps"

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
    (FOLDER / "loom").write_text(os.environ["LOOM"] + "\n")
    assert git("rev-parse", "HEAD^{tree}") == "6db547bdbb396d799a2ac619d9907773456c1792"
    assert (EXPORTED / "revision").read_text().strip() == os.environ["PROFILE_SOURCE"]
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



def validate(name, data):
    tests = DOC / (name + ".test.loom")
    names = re.findall(r'^test\s+"([^"]+)"', tests.read_text(), re.M)
    actual = {test["name"]: test.get("error") for test in data["tests"]}
    assert len(names) == len(data["tests"]) == len(actual) == COUNTS[name] and set(names) == set(actual)
    assert data["passed"] + data["failed"] == COUNTS[name]
    assert data["failed"] == sum(value is not None for value in actual.values())
    assert data["ok"] == (data["failed"] == 0)
    if name == "qr.studio": assert CENTER in actual and GIFTS in actual
    if name == "qr.motion": assert WRAP in actual
    report(f"### {name} via {MODE} at {REV[:10]}")
    report(f"- {data['passed']} passed, {data['failed']} failed")
    for test, error in actual.items():
        if error or test in (GIFTS, CENTER, WRAP):
            report("- " + test + " — " + (error or "passed"))
    return {test: message for test, message in actual.items() if message}



def inspect_geometry(program, options):
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as folder:
        scratch = Path(folder)
        for file in DOC.glob("qr.*"):
            if file.is_file() and file.name.endswith(".loom") and ".test." not in file.name:
                shutil.copyfile(file, scratch / file.name)
                assert digest(file) == digest(scratch / file.name)
        mock = json.loads((DOC / "qr.studio.mock.json").read_text())
        coded = mock["scenarios"]["coded"]
        assert set(coded) == {"libraries"}
        coded["actions"] = [
            {"set": {"address":"telegram", "sheetOpen":False, "revealed":True, "contactOnly":False}},
            {"handle":{"name":"change", "args":["data"]}},
        ]
        (scratch / "qr.studio.mock.json").write_text(json.dumps(mock))
        view = run([program, "tree", scratch / "qr.studio.loom", "--scenario", "coded", "--element", "card", "--tokens", "32000", *options], "-drawn")
        rows = [item for item in view["elements"] if item.get("id") in ("card","card-face","code")]
        frames = {item["id"]: item["frame"] for item in rows}
        report("- Independently inspected transformed frames " + str(frames))
        assert set(frames) == {"code","card-face","card"} and len(rows) == 3
        assert all(item.get("visible") for item in rows)
        x,y,w,h = frames["code"]
        assert [w,h] == [200,200]
        for container in ("card-face", "card"):
            a,b,c,d = frames[container]
            assert c == 300 and d == 319
            assert x-a == (c-w)/2 == 50 and y-b == 50


def verify_profile():
    checks = json.loads((EXPORTED / "manifest.json").read_text())
    assert manifest(PROFILE) == checks and len(checks) == 173
    assert checks["profile.json"] == "9f5ef1d52e9a432c3dd36247d0a59dc0d8c239a3d0e234d36fdd5640a5234035"
    return checks


def main():
    checked()
    checks=verify_profile()
    program = ROOT.parent / "native/loom-tools"
    assert digest(program) == os.environ["BINARY_SHA"]
    report("- Unmodified native tool " + digest(program))
    report("- Verified all " + str(len(checks)) + " exported files from " + os.environ["PROFILE_SOURCE"][:10])
    options = ["--json", "--repo", ROOT, "--profile", PROFILE]
    if sys.argv[1] == "studio":
        outcomes = run([program, "test", "qr.studio", *options], "-qr-studio")
        failed = validate("qr.studio", outcomes)
        assert checks == verify_profile()
        checked()
        if failed:
            sys.exit("One or more original studio cases failed")
    elif sys.argv[1] == "geometry":
        inspect_geometry(program, options)
        assert checks == verify_profile()
        checked()
    else:
        sys.exit("Unknown action")


if __name__ == "__main__":
    main()
