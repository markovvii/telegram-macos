"""Run Release XCTest in the full Telegram graph. Call only from wallpaper-package.yml."""
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import time

root = Path.cwd()
checks = Path(__file__).resolve().parent
temp = Path(os.environ["RUNNER_TEMP"])
report = temp / "package-report"
patch = checks / "wallpaper.patch"
wiring = ("SettingsWiringTests", "PageWiringTests", "ThemeExportTests",
          "SkinWiringTests", "LibraryWiringTests", "LibraryImagesTests")
ansi = re.compile(r"\x1b\[[0-9;]*m")
case = re.compile(r"^Test Case '([^']+)' (passed|failed|skipped)\b")


def git(*args):
    return sp.check_output(["git", *args], text=True).strip()


def require(condition, reason):
    if not condition:
        raise SystemExit(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(phase):
    require(git("rev-parse", "HEAD") == os.environ["SOURCE"], "Client changed")
    require(git("write-tree") == os.environ[phase.upper() + "_TREE"], "Unexpected index")
    git("diff", "--cached", "--check")
    git("diff", "--exit-code", "--", "packages/SettingsUI", "packages/AppWiring",
        "packages/TelegramHost", "packages/Loom", "rust/Cargo.lock")
    for path, key in (("submodules/telegram-ios", "IOS"), ("packages/Loom", "LOOM")):
        require(git("-C", path, "rev-parse", "HEAD") == os.environ[key], path + " changed")
    sp.run(["sha256sum", "--check", "--quiet", str(report / "libraries.sha256")], check=True)


def inventory(package):
    tests = root / "packages" / package / "Tests"
    names = set()
    for path in tests.rglob("*Tests.swift"):
        if package == "AppWiring" and path.stem not in wiring:
            continue
        if path.name == "BirthdayFocusTests.swift":
            continue  # Excluded by the portable SettingsUI manifest.
        text = path.read_text()
        for method in re.findall(r"\bfunc (test\w+)\(", text):
            if path.stem == "SettingsSearchKeyboardTests" and method != "testReactivationSwitchingAndDeactivationLeaveNoStaleHandlers":
                continue  # Two other methods are inside #if os(macOS).
            names.add(path.stem + "." + method)
    require(len(names) == {"SettingsUI": 172, "AppWiring": 79}[package],
            f"Test inventory changed for {package}: {len(names)}")
    if package == "AppWiring":
        require(Counter(name.split(".")[0] for name in names) == dict(zip(wiring, (4, 38, 1, 3, 26, 7))),
                "Wrong AppWiring inventory")
    return names


def run_tests(phase, package, group, argv, env):
    label = f"{phase}-{package}-{group}"
    log = report / (label + ".log")
    runtime = temp / label
    runtime.mkdir(mode=0o700)
    cli = ["timeout", "-k", "40s", "160m" if group in ("all", "settings") else "15m",
           "xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp", "dbus-run-session", "--", *argv]
    profile = "wall-" + label.lower() + "-" + os.environ["GITHUB_RUN_ID"]
    print(shlex.join(cli))
    started = time.monotonic()
    with log.open("wb") as stream:
        rc = sp.run(cli, stdout=stream, stderr=sp.STDOUT, env=env | {
            "TG_ISOLATED_PROFILE": profile, "XDG_RUNTIME_DIR": str(runtime), "TZ": "UTC",
        }).returncode
    records, errors, tail, built = [], [], [], False
    with log.open("rb") as raw, gzip.open(str(log) + ".gz", "wb", compresslevel=1) as archive:
        for data in raw:
            archive.write(data)
            line = ansi.sub("", data.decode("utf8", "replace").rstrip())
            built |= line.startswith(("Build complete!", "Test Suite ", "Test Case "))
            match = case.match(line)
            if match:
                name, result = match.groups()
                records.append((".".join(name.split(".")[-2:]), result))
            if len(errors) < 10 and ("error:" in line or "error while loading" in line or "fatal error" in line):
                errors.append(line[:380])
            tail = tail[-6:] + [line[:300]]
    log.unlink()
    print(label, "return code", rc, "elapsed", round(time.monotonic() - started), "s", Counter(v for _, v in records))
    if rc or not records:
        print("\n".join(errors + tail))
    return rc, records, built


def products(package, phase, env, host):
    built = root / "packages" / package / ".build"
    runner = "AppWiringTests" if package == "AppWiring" else "SettingsUIAccountResetTests"
    targets = [p for name in (runner + "-test-runner", package + "PackageTests.xctest")
               for p in built.rglob(name) if p.is_file() and os.access(p, os.X_OK)]
    paths = {}
    require(targets, f"Could not identify the {package} XCTest executable")
    for path in targets:
        deps = sp.check_output(["ldd", path], env=env, text=True)
        require("not found" not in deps, "Unresolved test library")
        linked = re.search(r"libloom_gpui\.so => (\S+)", deps)
        require(linked and Path(linked[1]).samefile(host), "Tests used a different renderer")
        paths[str(path.relative_to(root))] = digest(path)
    for path in built.rglob("settings.appearance.loomb"):
        if path.is_file() and path.parent.name == "Loom":
            paths[str(path.relative_to(root))] = digest(path)
    (report / f"{phase}-{package}-products.json").write_text(json.dumps(paths, indent=2))
    print("Release runner and compiled appearance document", paths)
    documents = {p: sha for p, sha in paths.items() if p.endswith("settings.appearance.loomb")}
    require(documents, f"Missing compiled settings.appearance for {package}")
    if phase == "after":
        original = json.loads((report / f"before-{package}-products.json").read_text())
        old = {sha for p, sha in original.items() if p.endswith("settings.appearance.loomb")}
        require(old and old.isdisjoint(documents.values()),
                f"{package} could be using a stale settings.appearance document")


def main():
    require(sys.platform == "linux" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and root == Path(os.environ["GITHUB_WORKSPACE"]) / "app"
            and root.parent / "checks" == checks, "Expected the dedicated Linux CI workspace")
    sys.path.insert(0, str(root / "packages/TelegramHost"))
    import build
    engine = temp / "engine"
    native = engine / "native/target/release"
    env = os.environ | build.variables(engine, native_library=native)
    host = Path(env["LOOM_HOST_LIBRARY"])
    calls = Path(env["CLIENT_CALLS_LIBRARY"])
    env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(host), str(calls), env.get("LD_LIBRARY_PATH")]))
    libraries = [host / "libloom_gpui.so", calls / "libcall_engine.so", calls / "libopus.a",
                 root / "core-xprojects/speech-native/build/libtelegram_speech.a",
                 native / "libclient_native.a", root / "rust/app/build/libloom_bridge.a", root / "rust/Cargo.lock"]
    with (report / "libraries.sha256").open("w") as stream:
        for lib in libraries:
            require(lib.is_file() and lib.stat().st_size, f"Missing {lib}")
            print(digest(lib), " " + str(lib), file=stream)
    suites = {name: inventory(name) for name in ("SettingsUI", "AppWiring")}
    rows = []
    observed = {}
    for phase in ("before", "after"):
        if phase == "after":
            verify("before")
            git("apply", "--index", "--whitespace=error", str(patch))
            (report / "staged.txt").write_text(git("diff", "--cached", "--stat") + "\n")
        verify(phase)
        for package, expected in suites.items():
            argv = ["swift", "test", "--package-path", "packages/" + package, "--configuration", "release",
                    "--manifest-cache", "none", "--jobs", "4", "--disable-swift-testing",
                    "-Xswiftc", "-enable-testing", "-Xswiftc", "-gnone", "-Xswiftc", "-DSAMPLE_ACCOUNT",
                    "-Xswiftc", "-use-ld=lld"]
            for arg in ("-z", "nostart-stop-gc", "-L" + str(host), "-rpath", str(host), "-rpath", str(calls),
                        "--as-needed", "-lloom_gpui", "--no-as-needed", "-lfreetype", "-lfontconfig"):
                argv += ["-Xlinker", arg]
            groups = {"all": ()} if package == "SettingsUI" else {"settings": wiring[:1], "pages": wiring[1:2], "related": wiring[2:]}
            results, exits = [], {}
            for group, classes in groups.items():
                flags = ["--skip-build"] if group in ("pages", "related") else []
                if classes:
                    flags += ["--filter", "|".join(classes)]
                rc, records, built = run_tests(phase, package, group, argv + flags, env)
                exits[group] = rc
                results.extend(records)
                if group == "settings" and not built and rc:
                    break
            passed = {name for name, result in results if result == "passed"}
            seen = Counter(name for name, _ in results)
            observed[phase, package] = passed
            entry = dict(phase=phase, package=package, exits=exits, records=results, missing=sorted(expected - seen.keys()),
                         unexpected=sorted(seen.keys() - expected), duplicates=sorted(k for k in seen if seen[k] > 1),
                         failed=[name for name, result in results if result != "passed"])
            entry["ok"] = not any(exits.values()) and seen == Counter(expected) and passed == expected
            if phase == "after":
                baseline = observed["before", package]
                entry.update(new_failures=sorted(baseline - passed), newly_passing=sorted(passed - baseline))
            if results:
                try:
                    products(package, phase, env, libraries[0])
                except (SystemExit, OSError, sp.CalledProcessError) as error:
                    entry.update(ok=False, artifact_error=str(error))
            rows.append(entry)
            (report / "results.json").write_text(json.dumps(rows, indent=2))
            print({k: v[:10] if isinstance(v, list) else v for k, v in entry.items() if k != "records"})
            counts = Counter(name.split(".")[0] for name in passed)
            print("Passed by suite", sorted(counts.items()))
            with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
                status = "pass" if entry["ok"] else "failed"
                print(f"* {phase} {package} — {status}, {len(passed)}/{len(expected)} tests passed, exit codes {exits}", file=summary)
            verify(phase)
            sp.run(["df", "-h", "."], check=True)
    require(all(row["ok"] for row in rows), "Inspect the per-package test records in results.json")


if __name__ == "__main__":
    main()
