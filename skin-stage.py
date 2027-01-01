"""Measure order-dependent menu failures with the same renderer and unchanged assertions."""
import json
from pathlib import Path
import subprocess as sp
import sys
import packages as p
from resilient import parse, run, FLAGS, test

ENTRY = "QrStudioCardPictureTests.testCardExportPrintsInkAndUsername"
SKIN = "SkinPaletteTests"
FAILURES = {
    SKIN + ".testChromeTokensReachTheHostsAndClearWithoutASkin",
    SKIN + ".testLazySubmenusTakeTheSkinItemHeight",
}
FIXTURE = "packages/SettingsUI/Tests/SettingsUIAccountResetTests/QrStudio/QrStudioPictureTestCase.swift"
REFERENCE = "2dbcaf7f5fa4a3e7069e541152ce2d4182c8e5a1"
SUITE = "SettingsUI"


def git(*args):
    return sp.check_output(["git", *args], cwd=p.APP, text=True)


def verify():
    git("fetch", "--quiet", "--no-tags", "--depth=1", "origin", REFERENCE)
    assert git("rev-parse", "FETCH_HEAD").strip() == REFERENCE
    different = git("diff", "--name-only", "HEAD", REFERENCE, "--", "packages/SettingsUI", "packages/AppWiring").splitlines()
    assert different == ["packages/SettingsUI/Sources/SettingsUI/Loom/qr.studio.test.loom"], different
    assert git("rev-parse", "HEAD:" + FIXTURE).strip() == "312ba964a6edce1ae514ecb40a2842825213cbfd"
    changes = git("diff", "--stat", "HEAD", REFERENCE, "--", "packages/SettingsUI", "packages/AppWiring")
    (p.LOG / "test-revision.txt").write_text(REFERENCE + "\n" + changes)
    p.report("SettingsUI and AppWiring match 2dbcaf7f5 except for the QR page test document. This job uses the original Rust inputs of b533820b88.")


def cases(env, name, qr):
    expression = SKIN
    if qr:
        expression = ENTRY.replace(".", "/") + "$|" + expression
    code, lines = run(env, name, ["--filter", expression])
    results, errors = parse(code, lines)
    actual = [key for key in results if key.startswith(SKIN + ".")]
    if not FAILURES <= set(actual) or len(actual) + int(qr) != len(results):
        sys.exit("Unexpected suite subset " + str(results))
    if qr and (next(iter(results)) != ENTRY or results.get(ENTRY) != "passed"):
        sys.exit("A QR picture did not pass before the menu tests")
    data = dict(cases=results, errors=errors, order=list(results))
    (p.LOG / (name + ".json")).write_text(json.dumps(data, indent=2))
    p.report(f"- {name}, {len(actual)} skin cases, failures {sorted(errors)}")
    for messages in errors.values():
        for message in messages:
            p.report("  - " + message)
    return data


def main():
    mode = sys.argv[1]
    if mode == "verify":
        return verify()
    env = p.environment(SUITE)
    if mode == "plain":
        cases(env, "skin-only", False)
    elif mode == "mixed":
        cases(env, "unrestored", True)
    elif mode == "fix":
        sp.run(["git", "apply", "--whitespace=error", str(p.ROOT / "checks/restore-surface.patch")], cwd=p.APP, check=True)
        assert git("diff", "--name-only", "HEAD", "--", "packages").splitlines() == [FIXTURE]
        (p.LOG / "applied.patch").write_text(git("diff", "--", FIXTURE))
        code, _ = p.record("fixed-build", ["xvfb-run", "-a", "swift", "build", "--build-tests", *FLAGS], env, 35)
        sys.exit(code)
    elif mode == "check":
        fixed = cases(env, "restored", True)
        plain, mixed = [json.loads((p.LOG / (name + ".json")).read_text()) for name in ("skin-only", "unrestored")]
        if (len(plain["cases"]) != len(fixed["cases"])-1 or set(mixed["cases"]) != set(fixed["cases"])
                or list(mixed["cases"]) != list(fixed["cases"]) or set(mixed["errors"]) != FAILURES
                or any(result != "passed" for result in [*plain["cases"].values(), *fixed["cases"].values()])):
            sys.exit("The single surface restoration did not isolate the order dependency. Inspect the logs.")
        p.report("The menu tests pass alone, fail immediately after a QR picture, and pass in that same order when the QR test restores the previous surface factory.")
    elif mode == "full":
        test(env, "clean")
    else:
        sys.exit("Unexpected mode")


if __name__ == "__main__":
    main()
