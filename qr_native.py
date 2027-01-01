"""Validate a previously built Rust/C++ artifact against the two unmodified Swift trees."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys

UPSTREAM = "5ae253f3a522ef8906611ef4fec3b026a17f2aa0"
OLD_TREE = "d2daffb18c4416b00967e171a6327f8ae88bdec6"
NEW_TREE = "45834ba227207297955187823ce1971817b1cae2"
COMMON = "fc6c479efb3d8bf7c1747de88e4e56e2943064ad"
IOS_GITLINK = "3424044f5e30f889be71d1c5f54e7dd8f7614a12"
ROOT = Path(os.environ["GITHUB_WORKSPACE"])
PREFIX = "packages/PlatformServices/Sources/"
FILES = {
    "PlatformLinux/DesktopNotificationError.swift": "b5981f966cc1bffac9806be71c50f201cfba3aa4",
    "PlatformLinux/PortalAccessibility.swift": "a11a6fda93e6c4e376e43685986412e67341683a",
    "PlatformLinux/PortalRGB.swift": "9d1d383842ddf091c2f5fd8ba3431de020502093",
    "PlatformWindows/WindowsFeedback.swift": "efb79b541450629449c5909cd4f4e2ce4c1f150d",
    "PlatformWindows/WindowsWorkspace.swift": "de3a40d95b7ae3cd7fc81541e70d9c73447f9541",
}
EXPECTED = {PREFIX + name: oid for name, oid in FILES.items()}
LARGEST = "QrStudioCardPictureTests.testLargestCodePrintsEveryModule"
STORY = "QrStudioExportRendererPictureTests.testStoryCanvas"
CARD = "QrStudioCardPictureTests.testCardExportPrintsInkAndUsername"
PICKER = "PageWiringTests.testThePickerNumbersItsEmojiInTheirOrder"
OLD_PICKER = "QrStudioSessionTests.testSelectionNumbersCustomAndUnicodeEmojiInOrder"


def git(*args):
    return sp.check_output(["git", *args], cwd=ROOT / "app", text=True).strip()


def metadata():
    return dict(upstream=UPSTREAM, from_tree=OLD_TREE, platform_tree=NEW_TREE, common=COMMON, files=EXPECTED, ios_gitlink=IOS_GITLINK)


def match_inputs(old, current):
    def row(oid):
        return f"040000 tree {oid}\tpackages/PlatformServices\n".encode()
    if old.count(row(OLD_TREE)) != 1 or current.count(row(NEW_TREE)) != 1:
        sys.exit("Unexpected PlatformServices tree ID")
    # Only the five Swift source blobs restored by the new parent differ. They are compiled from the checkout.
    if current.replace(row(NEW_TREE), row(OLD_TREE)) != old:
        sys.exit("Different native input, compiler, Loom revision or public iOS revision")


def validate():
    log = ROOT / "logs"
    if git("rev-parse", "HEAD") != os.environ["SOURCE"] or git("-C", "packages/Loom", "rev-parse", "HEAD") != os.environ["LOOM"]:
        sys.exit("Wrong checkout")
    if git("rev-parse", "HEAD:submodules/telegram-ios") != IOS_GITLINK or git("-C", "submodules/telegram-ios", "rev-parse", "HEAD") != os.environ["IOS"]:
        sys.exit("Different iOS inputs")
    git("diff", "--exit-code", "--ignore-submodules=all", "HEAD")
    if git("rev-parse", "HEAD:packages/PlatformServices") != NEW_TREE or git("rev-parse", "HEAD:packages/PlatformServices/Sources/PlatformServices") != COMMON:
        sys.exit("Unexpected platform package")
    if {path: git("hash-object", "--", path) for path in EXPECTED} != EXPECTED:
        sys.exit("Different Swift sources for the inherited PlatformServices fix")
    old = (ROOT / "native/inputs").read_bytes()
    current = (log / "native-inputs").read_bytes()
    match_inputs(old, current)
    (log / "native-original-inputs").write_bytes(old)
    (log / "platform.json").write_text(json.dumps(metadata(), sort_keys=True, indent=2))
    print("Rust and C++ inputs, toolchains and iOS match. The new parent already includes all five Swift files.")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(f"### {os.environ['SUITE']} / {os.environ['SIDE']} on the updated upstream base", file=summary)
        print(f"Unmodified source `{os.environ['SOURCE']}`. The only difference from the native artifact's recorded input trees is the verified PlatformServices Swift change in upstream `{UPSTREAM}`.", file=summary)


def compare():
    import compare as c
    c.report("## Swift tests on the updated upstream parent and the QR candidate")
    c.report(f"Both source trees include `{UPSTREAM}`. No changes were applied to the checkout.")
    for name in ("SettingsUI-before", "QrStudioUI-before", "SettingsUI-after", "AppWiring-before", "AppWiring-after"):
        folder = Path("results") / ("qr-" + name)
        file = folder / "platform.json"
        if not file.is_file() or json.loads(file.read_text()) != metadata():
            c.ERRORS.append("Missing or different PlatformServices files for " + name)
        if name == "SettingsUI-after":
            source = json.loads((folder / "source.json").read_text()) if (folder / "source.json").is_file() else {}
            if (source.get("sha") != os.environ["CHANGE"] or source.get("grep") != 1
                    or source.get("paths") != [] or source.get("files") != [] or LARGEST not in source.get("tests", {})):
                c.ERRORS.append("Missing repository or largest-code checks")
    settings = c.read("SettingsUI", "before", "clean")
    qr = c.read("QrStudioUI", "before", "clean")
    after = c.read("SettingsUI", "after", "clean")
    wiring_base = c.read("AppWiring", "before", "clean")
    wiring_after = c.read("AppWiring", "after", "clean")
    for side in ("before", "after"):
        folder = Path("results") / ("qr-AppWiring-" + side)
        if (folder / "wiring.retry").exists():
            retried = c.read("AppWiring", side, "wiring")
            if retried:
                c.report(f"Separate gift-fixture diagnostic on {side} — {sum(status != 'passed' for status in retried['cases'].values())} issues")
    if qr and qr["mode"] == "bridge":
        c.report("The original QR target additionally required explicit linkage of the Rust bridge. Its failed first attempt remains recorded.")
    for title, tests, required in (("original QR", qr, [LARGEST, CARD, OLD_PICKER]), ("final SettingsUI", after, [LARGEST, CARD, STORY]), ("new picker", wiring_after, [PICKER])):
        if not tests:
            continue
        for key in required:
            result = tests["cases"].get(key, "absent")
            c.report(f"- {title}, {result} `{key}`")
            if result != "passed":
                c.ERRORS.append(f"Required case in {title} did not pass — {key}")
    c.compare("SettingsUI with QR tests", [settings, qr], [after])
    c.compare("AppWiring", [wiring_base], [wiring_after])
    if c.ERRORS:
        for error in c.ERRORS:
            c.report("- " + error)
        sys.exit(1)
    c.report("No new failures or skips found on this pair. Existing failures retain their status in the individual jobs.")


if __name__ == "__main__":
    if sys.argv[1:] == ["validate"]:
        validate()
    elif sys.argv[1:] == ["compare"]:
        compare()
    else:
        sys.exit("Expected validate or compare")
