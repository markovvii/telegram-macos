"""Build a test-only package from the 3604dd4e client with app-bar-more.patch applied."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess


TARGET = Path("Tests/LoomTelegramUITests")
FULL = {
    "LinearProgressTests": "9d2efe027a819961d4b2b643ef79dd5afff218f67e5dde61c5540c650010cb45",
    "PreciseSliderTests": "585fba20058efc66006912b3516775c8d158c27ba5447fd8bf63707f80ea701b",
    "SliderKnobTests": "20a36b9ccfc7acb823cf4c547b134df874c9c73bc6f996d5af032a500f7c6631",
}
LEAK = {
    (111, 117): "d8214400eccdae8ff7a8f9e8bc21ae90a999de9134a4ce74e455e3523251e3aa",
    (162, 176): "e55d54e47d737647c233053e49d0b00b3946c6bf7a8d307e693e8bb1b7f9fc4a",
}
HELPERS = {
    "ButtonTestSupport": [(1, 6), (24, 31), (39, 42), (50, 64)],
    "ImageSourceTests": [(1, 11)],
    "Portable/TestViews": [],
    "VerticalSliderTests": [(1, 12)],
    "WindowTestCase": [(1, 22), (26, 39), (53, 60)],
}
FIXTURES = "free plain ranges scrub-deferred scrub-live scrub-phases seek stop".split()


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def checked(data, expected, label):
    actual = sha256(data).hexdigest()
    require(actual == expected, f"Unexpected {label} SHA-256 {actual}")
    return data


def slices(data, ranges):
    lines = data.splitlines(keepends=True)
    return b"\n".join(b"".join(lines[first - 1:last]) for first, last in ranges)


def manifest(client, loom):
    products = "LoomCore LoomCompiler LoomUI LoomTools LoomAudio LoomCoreAnimation LoomGeometry LoomAudioPayload Loom2D Loom3D"
    deps = ",\n".join(f'            .product(name: "{name}", package: "Loom")' for name in products.split())
    return f"""// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "FocusBars",
    platforms: [.macOS(.v10_13)],
    dependencies: [
        .package(name: "Loom", path: {json.dumps(str(loom), ensure_ascii=False)}),
        .package(name: "LoomTelegram", path: {json.dumps(str(client), ensure_ascii=False)})
    ],
    targets: [
        .testTarget(name: "LoomTelegramUITests", dependencies: [
            .product(name: "LoomTelegram", package: "LoomTelegram"),
{deps}
        ])
    ]
)
""".encode()


def selected(client):
    loom = client.parent / "Loom"
    require((loom / "Package.swift").is_file(), "Missing sibling packages/Loom")
    checked((client / "Package.swift").read_bytes(),
            "98b5db68b4c69cc0ebadddaf443da0dac66e4c158b5274c62645ac4d751ab34a", "LoomTelegram manifest")
    files = {Path("Package.swift"): manifest(client, loom)}
    for name, digest in FULL.items():
        path = TARGET / (name + ".swift")
        files[path] = checked((client / path).read_bytes(), digest, name)
    leak = TARGET / "LeakTests.swift"
    data = checked((client / leak).read_bytes(),
                   "34a57dcf709332c8a27fcba419e47991e8eedaec3160673e8958beafa075c401", "LeakTests")
    files[leak] = slices(data, [(1, 8), (26, 30), (50, 59), (74, 110), *LEAK, (220, 220), (806, 812), (819, 819)])
    helpers = []
    for name, ranges in HELPERS.items():
        path = TARGET / (name + ".swift")
        data = (client / path).read_bytes()
        helpers.append(data)
        files[path] = slices(data, ranges) if ranges else data
    checked(b"\0".join(helpers), "6fdddbe821976ee5d83bfcd9434ce92f9efbcd9c0712e2bccfd9b451701ddb67", "helpers")
    fixtures = []
    for name in FIXTURES:
        path = Path("Tests/Fixtures") / f"linear-{name}.loom"
        files[path] = (client / path).read_bytes()
        fixtures.append(files[path])
    checked(b"\0".join(fixtures), "633b66879cd9b0a31f3b95932773654acb90801664644577edc2c8d1b4a23e73", "fixtures")
    return files


def verify(client, out, files):
    actual = {p.relative_to(out) for p in (out / "Tests").rglob("*") if not p.is_dir()}
    require(actual == set(files) - {Path("Package.swift")}, "Unexpected set of test files")
    for path, data in files.items():
        dst = out / path
        require(dst.resolve() == dst and dst.read_bytes() == data, f"Changed copy of {path}")
    for name, digest in FULL.items():
        path = TARGET / (name + ".swift")
        require((client / path).read_bytes() == (out / path).read_bytes(), f"Changed {name}")
        print(f"{digest}  {path}")
    leak = (out / TARGET / "LeakTests.swift").read_bytes()
    require(leak.count(b"try assertViewFreed(") == 2, "Expected exactly two leak cases")
    original = (client / TARGET / "LeakTests.swift").read_bytes()
    for span, digest in LEAK.items():
        block = checked(slices(original, [span]), digest, str(span))
        require(leak.count(block) == 1, f"Changed LeakTests block {span}")
        print(f"{digest}  LeakTests.swift {span}")
    paths = sorted((out / TARGET).rglob("*.swift"))
    tests = {(p.stem, name) for p in paths for name in re.findall(r"^    func (test\w+)\(", p.read_text(), re.M)}
    require(len(tests) == 27 and {c for c, _ in tests} == set(FULL) | {"LeakTests"}, "Unexpected test selection")
    subprocess.run(["swiftc", "-frontend", "-parse", *paths], check=True)
    subprocess.run(["swiftc", "-frontend", "-parse", out / "Package.swift"], check=True)
    print(f"Verified {len(tests)} test methods, 2 leak cases and {len(FIXTURES)} fixtures in {out}")
    return tests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-path", type=Path, default=Path("packages/LoomTelegram"))
    parser.add_argument("--verify", action="store_true", help="Only check the existing temporary selection")
    parser.add_argument("--results", type=Path, help="Also confirm every expected XCTest passed")
    args = parser.parse_args()
    client = args.package_path.resolve(strict=True)
    require(os.environ.get("RUNNER_TEMP"), "Set RUNNER_TEMP to a private temporary directory")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    out = temp / "focus-bars"
    require(temp.is_dir() and client.parent.parent not in out.parents and not out.is_symlink(),
            "Expected temporary output outside the checkout")
    require(os.environ.get("LOOM_PORTABLE") != "1", "Expected native macOS tests")
    files = selected(client)
    if not args.verify and not args.results:
        out.mkdir(mode=0o700)
        for path, data in files.items():
            dst = out / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("xb") as file:
                file.write(data)
    tests = verify(client, out, files)
    if args.results:
        log = args.results.read_text(errors="replace")
        passed = re.findall(r"Test Case .*?\b(\w+Tests)[ ./](test\w+)\]?' passed\b", log)
        require(len(passed) == len(tests) and set(passed) == tests, f"Missing tests {sorted(tests - set(passed))}")
        print(f"Confirmed {len(tests)} passing XCTest cases")


if __name__ == "__main__":
    main()
