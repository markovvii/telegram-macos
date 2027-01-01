"""Run three unmodified QR suites and inspect a separate copy of the layout."""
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
MODE = sys.argv[1]
assert MODE in ("linux", "native") and (sys.platform == "darwin") == (MODE == "native")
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
    "qr.studio.test.loom": "386997c9e463ab8280acea0cb4a1741e07160bd9",
    "qr.studio.mock.json": "8b45b4a8208053de33417ab2aeddeeebd95172a5",
    "qr.motion.loom": "556c291da9d9e2f3acdf0c0e3b155f8fa884232b",
    "qr.motion.test.loom": "fbccdce370faf5f2e1417c9d48cc9c1a9082bde7",
}
COUNTS = {"qr.studio": 33, "qr.motion": 3, "qr.username": 2}
GIFTS = "without gifts the whole button is in the panel and a low window scrolls to it"
CENTER = "the code and the username are centred in the card"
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


def observe(program, options):
    # This supplementary, isolated test copy records individual measurements via
    # value diagnostics. Only the original suites above count as product tests.
    source = (DOC / "qr.studio.test.loom").read_text()
    def body(head):
        text = source.split('test "' + head + '" {', 1)[1].split("\n}", 1)[0].strip("\n")
        return [line for line in text.splitlines() if not line.strip().startswith("expect(")]
    before = body(GIFTS)
    assert before[2].strip() == "advance(600)" and before[-1].strip().startswith("scroll(")
    assert before[-2].strip() == "advance(600)"
    center = body(CENTER)
    chunks = []
    def add(title, actions, values):
        for field in values:
            label = title + " " + field.replace('"', '')
            chunks.extend(['test "' + label + '" {', *actions, "    expect(" + field + " == 999999)", "}", ""])
    fields = ['element("' + key + '").frame.' + dim
              for key in ["sheet", "sheet-header", "gifts-empty", "browse-gifts"]
              for dim in ["y", "height"]]
    fields += ['element("browse-gifts").visible', 'element("gifts-empty").frame.width']
    add("tall", before[:3], fields)
    add("short", before[:-1], fields)
    add("scrolled", before, fields)
    add("center", center, ["usernameLine." + key for key in ["x", "y", "width", "sign", "body", "size", "top", "signTop"]]
        + ['element("code").frame.x', 'element("code").frame.y', 'element("card").frame.x', 'element("card").frame.y'])
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as folder:
        scratch = Path(folder)
        for file in DOC.glob("qr.*"):
            if file.is_file() and ".test." not in file.name:
                shutil.copyfile(file, scratch / file.name)
                assert digest(file) == digest(scratch / file.name)
        (scratch / "qr.studio.test.loom").write_text("\n".join(chunks))
        result = run([program, "test", scratch / "qr.studio.loom", *options], "-dimensions")
    measurements = {}
    for entry in result["tests"]:
        error = entry.get("error") or ""
        part = re.search(r" is (.+), expected 999999", error)
        measurements[entry["name"]] = part.group(1) if part else error
    print("Independent geometry observations", json.dumps(measurements, indent=2))
    (LOG / (MODE + "-measured.json")).write_text(json.dumps(measurements, indent=2))
    assert len(measurements) == len(fields) * 3 + 12


def main():
    checked()
    options = ["--json", "--repo", ROOT, "--profile", PROFILE]
    if MODE == "linux":
        studio = run(["bash", "tools/loom/loom", "test", "qr.studio", "--json"], "-qr-studio")
        program = Path(json.loads((BUILD / "compiler.key").read_text())[2])
        assert program.name == "loomc"
        source, = BUILD.glob("profile-*")
        checks = manifest(source)
        shutil.copytree(source, PROFILE)
        (FOLDER / "manifest.json").write_text(json.dumps(checks, indent=2, sort_keys=True))
    else:
        checks = json.loads((EXPORTED / "manifest.json").read_text())
        assert manifest(PROFILE) == checks
        program = Path(os.environ["RUNNER_TEMP"]) / "desktop/release/loom-tools"
        studio = run([program, "test", "qr.studio", *options], "-qr-studio")
    report("- Binary " + program.name + " SHA256 " + digest(program))
    report("- Verified " + str(len(checks)) + " exported files, profile.json SHA256 " + checks["profile.json"])
    suites = {"qr.studio": studio}
    for page in ("qr.motion", "qr.username"):
        suites[page] = run([program, "test", page, *options], "-" + page.replace(".", "-"))
    failures = {name: validate(name, data) for name, data in suites.items()}
    assert manifest(PROFILE) == checks
    checked()
    observe(program, options)
    assert manifest(PROFILE) == checks
    checked()
    if any(failures.values()): sys.exit("Some original QR tests failed; see their separate JSON reports.")


if __name__ == "__main__":
    main()
