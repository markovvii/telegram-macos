"""Run one whole Swift test target on Windows and keep the original diagnostics."""
import os
from pathlib import Path
import re
import subprocess as sp
import sys

checks = {
    "AIAssistantUI": [
        "testFramerDecodesAStreamSplitAtEveryOffset",
        "testBuiltInHTMLMatchesPersistedWidgetSignatures",
        "testDraftSwitchRestoresSelectionAndAttachmentsAndSendingClearsOneChat",
    ],
    "AppWiring": [
        "testSceneEffectsHooksAreInstalled",
        "testThePhotoEditorIsConnectedAndHasItsStickers",
        "testTheTimerForExistingChatsAsksWhichOnes",
        "testEveryAppInstallsThePagesOfTheSettings",
    ],
}
assistant = [
    "testTheAssistantReachesAnAccount", "testTheAssistantKnowsTheSettingsOfTheApp",
    "testTheChatListShowsTheAssistant", "testTheAssistantAnswersOnceWithTheCodeOfALink",
]


def report(package, lane, log, code):
    expected = checks[package]
    if lane == "assistant" and package == "AppWiring":
        expected = expected + assistant
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    cases = {test for test in expected if any("Test Case " in line and test in line and " passed " in line for line in lines)}
    errors = [line for line in lines if re.search(r":\d+:\d+: error:|^error:|error LNK|lld-link: error|Fatal error|Test Case .* (failed|skipped)", line)]
    print(package, lane, "exit", code, flush=True)
    for line in list(dict.fromkeys(errors))[:100]:
        print(line[:700])
    for name in expected:
        print(name, "passed" if name in cases else "no passing result")
    for line in lines[-12:]:
        print(line[:700])
    if code:
        return code
    if len(cases) != len(expected) or not any(re.search(r"Executed [1-9]\d* tests, with 0 failures", line) for line in lines):
        return 1
    return 0


def main():
    package = sys.argv[1]
    lane = os.environ["CHECK"]
    if package not in checks or lane not in ("base", "assistant"):
        return 2
    log = Path(r"C:\logs") / (package + ".log")
    with log.open("wb") as target:
        result = sp.run(["swift", "test", "--build-system", "native", "--package-path", "packages/" + package,
                         "--scratch-path", r"C:\b", "-Xcxx", "-D_ALLOW_COMPILER_AND_STL_VERSION_MISMATCH",
                         "-Xlinker", "/STACK:8388608"], stdout=target, stderr=sp.STDOUT)
    return report(package, lane, log, result.returncode)


if __name__ == "__main__":
    sys.exit(main())
