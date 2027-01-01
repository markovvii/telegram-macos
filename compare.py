"""Compare complete reports, preserving any clean failure in its own job."""
import collections
import json
import os
from pathlib import Path
import sys

ERRORS = []
REMOVED = {
    "QrStudioCardPictureTests.testLargestCodePrintsEveryModule",
    "QrStudioCardTests.testCodeOriginCentresTheCodeInTheCardWidth",
    "QrStudioUsernameTextTests.testUsernamePlacementIsCentredInTheCard",
    "QrStudioUsernameTextTests.testUsernamePlacementKeepsTheLegacyBaselineAndBounds",
    "QrStudioExportMotionTests.testExportFramesFollowTheMotionDocumentClock",
    "QrStudioExportMotionTests.testSingleFrameAndMissingStickers",
    "QrStudioExportLayoutTests.testStoryCanvas",
    "QrStudioExportLayoutTests.testFrameStepKeepsThirtyFramesPerSecond",
    "QrStudioSessionTests.testNormalizedEmojiStripsVariationAndOptionalSkinTone",
    "QrStudioSessionTests.testNamesFindTheExactToneBeforeTheBareEmoji",
    "QrStudioSessionTests.testSelectionNumbersCustomAndUnicodeEmojiInOrder",
    "QrStudioSessionTests.testPaletteKeys",
    "qr.code / the shape fills the square it is given",
}


def report(text):
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(text, file=out)


def read(package, side, mode):
    folder = Path("results") / f"qr-{package}-{side}"
    file = folder / (mode + ".json")
    if mode == "clean" and package == "QrStudioUI" and not file.exists():
        file = folder / "bridge.json"
    if not file.exists() or not (folder / "revision").exists():
        ERRORS.append(f"Missing {package} {side} {mode}")
        return None
    expected = os.environ["BASE" if side == "before" else "CHANGE"]
    if (folder / "revision").read_text().strip() != expected or (folder / "loom").read_text().strip() != os.environ["LOOM"]:
        ERRORS.append(f"Wrong revision in {folder}")
        return None
    data = json.loads(file.read_text())
    if mode == "parsers":
        report(f"- Parser suites {side}, {data}")
        if not data or any(not item["count"] or item["status"] != "passed" for item in data.values()):
            ERRORS.append(f"Parser problem {side}")
    else:
        counts = dict(collections.Counter(data["cases"].values()))
        report(f"- {package} {side}, {file.stem}, {counts}")
        if not counts:
            ERRORS.append(f"No tests {package} {side}")
        if mode == "pages" and any(data["checks"].values()):
            ERRORS.append(f"Document check failed {side}")
    return data


def compare(label, left, right):
    report(f"### {label}")
    if not all(left + right):
        return
    def merge(items):
        merged, messages = {}, {}
        for data in items:
            if merged.keys() & data["cases"].keys():
                ERRORS.append("Duplicate test names in " + label)
            merged.update(data["cases"])
            messages.update(data["errors"])
        return merged, messages
    before, old = merge(left)
    after, new = merge(right)
    for name in sorted(before.keys() | after.keys()):
        was, now = before.get(name), after.get(name)
        if was == now == "passed":
            continue
        detail = ""
        if was == now == "failed":
            if old.get(name) and old.get(name) == new.get(name):
                detail = ", same diagnostics"
            else:
                detail = ", check differences in diagnostics"
                ERRORS.append("Different or absent diagnostics for " + name)
        report(f"- {was or 'absent'} → {now or 'absent'} `{name}`{detail}")
        if now is None:
            if name not in REMOVED:
                ERRORS.append("Unexpected removal of " + name)
        elif now != "passed" and was != now:
            ERRORS.append("New failure or skip in " + name)


def main():
    report("## Linux comparison")
    for side in ("before", "after"):
        read("fast", side, "parsers")
    compare("QR page tests", [read("pages", "before", "pages")], [read("pages", "after", "pages")])
    compare("LoomTelegramAPI", [read("fast", "before", "api")], [read("fast", "after", "api")])
    compare("AppWiring", [read("AppWiring", "before", "clean")], [read("AppWiring", "after", "clean")])
    for side in ("before", "after"):
        fixture = Path("results") / f"qr-AppWiring-{side}"
        if (fixture / "wiring.retry").exists():
            diagnostic = read("AppWiring", side, "wiring")
            if diagnostic and any(status != "passed" for status in diagnostic["cases"].values()):
                report(f"- Gift fixture retry on {side} still has failures. See the diagnostic log.")
    old = read("QrStudioUI", "before", "clean")
    if old and old["mode"] == "bridge":
        report("The original QR package needed explicit bridge linkage. All comparisons involving it are diagnostic.")
    compare("SettingsUI and QR tests combined", [read("SettingsUI", "before", "clean"), old], [read("SettingsUI", "after", "clean")])
    if ERRORS:
        for error in ERRORS:
            report("- " + error)
        sys.exit(1)
    report("No new failures or skips found among the compared tests. The clean jobs retain their own status.")


if __name__ == "__main__":
    main()
