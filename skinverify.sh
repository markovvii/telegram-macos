#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/results"
test "$(git rev-parse HEAD)" = "$SOURCE"
test "$(git rev-parse HEAD:packages/Loom)" = "$ENGINE"
git -c url.https://github.com/.insteadOf=git@github.com: submodule update --init --depth 1 -- packages/Loom
test "$(git -C packages/Loom rev-parse HEAD)" = "$ENGINE"
test "$(tools/loom/loom --print-bin-path)" = "$LOOM_BIN"
git apply --check ../checks/icon.patch

# SwiftPM packages the Telegram prelude and contract catalog with the CLI.
python3 -B - "$LOOM_BIN" <<'PY'
from pathlib import Path
import shutil, sys
source = Path("packages/LoomTelegram/Sources/LoomTelegram/Resources")
files = list(Path(sys.argv[1]).parent.rglob("TelegramLibraries.json"))
assert len(files) == 1, files
for src in source.rglob("*"):
    if src.is_file():
        dst = files[0].parent / src.relative_to(source)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        assert src.read_bytes() == dst.read_bytes()
print("LoomTelegram resources", files[0].parent)
PY

build=$(cd skins && python3 -B -c 'import pack; print(pack.app_build())')
test -n "$build"
for stage in before after; do
  if test "$stage" = after; then
    git apply --index ../checks/icon.patch
    git diff --cached --check
    test "$(git diff --cached --name-only)" = skins/tdesktop/components/MenuRowFrame.loom
  fi
  echo "Checking $stage on build $build"
  dir="$out/$stage"
  mkdir "$dir"
  # Retain the real lint status. Compare the full reports separately from the skin checks.
  status=0
  python3 -B tools/lint-skin-coverage --ci --json > "$dir/coverage.json" || status=$?
  echo "$status" > "$dir/coverage.status"
  echo "lint-skin-coverage --ci --json ($stage) exited $status"

  tools/loom/loom skin-check skins/tdesktop --build "$build" | tee "$dir/source.log"
  tools/loom/loom skin-report skins/tdesktop > "$dir/report.json"
  for layer in desktop-base tdesktop; do
    python3 -B skins/pack.py "skins/$layer" --output "$dir/$layer.tgskin"
  done
  tools/loom/loom skin-check "$dir/tdesktop.tgskin" --build "$build" --emit "$dir/tdesktop.compiled" | tee "$dir/archive.log"
  # Run the packer's source and contract checks with the verified external compiler.
  (cd skins && python3 -B - <<'PY'
import pack
from pathlib import Path
folder = Path("tdesktop").resolve()
errors = pack.check(folder) + pack.test_contracts(folder)
if errors:
    raise SystemExit("\n".join(errors))
print("tdesktop source and contract checks passed")
PY
  )
  LOOM_SKIN_SOURCE="$PWD/skins/tdesktop" LOOM_SKIN_STRICT=1 LOOM_DEVELOPER_CLI=0 \
    "$LOOM_BIN" export-profile "$dir/profile" --prelude-telegram
  shasum -a 256 "$dir/"{desktop-base.tgskin,tdesktop.tgskin,tdesktop.compiled} "$dir/profile/"{prelude.loom,icons.lvt}
done

python3 -B - "$out" "$build" <<'PY' | tee "$out/comparison.txt"
from hashlib import sha256
from pathlib import Path
import json, plistlib, sys
root = Path(sys.argv[1])
chain = ["desktop-base", "tdesktop"]
before, after = root / "before", root / "after"
def read(stage):
    report = json.loads((stage / "report.json").read_bytes())
    assert report["chain"] == chain and not report["failures"]
    assert report["implementations"]["MenuRowFrame"] == "tdesktop"
    assert "td_menu_select" in report["icons"]
    data = (stage / "tdesktop.compiled").read_bytes()
    offset = 4 + int.from_bytes(data[:4], "big")
    header = json.loads(data[4:offset])
    assert header["build"] == int(sys.argv[2]) and header["id"] == "tdesktop"
    assert header["layers"] == [[name, sha256((stage / (name + ".tgskin")).read_bytes()).hexdigest(), "official"] for name in chain]
    compiled = plistlib.loads(data[offset:])
    assert compiled["chain"] == chain and not compiled["failures"]
    assert compiled["implementations"]["MenuRowFrame"] == "tdesktop"
    assert compiled["icons"] and compiled["icons"] == (stage / "profile/icons.lvt").read_bytes()
    assert compiled["prelude"] == (stage / "profile/prelude.loom").read_text()
    package = json.loads((stage / "tdesktop.tgskin").read_bytes())
    row = package["components"].pop("MenuRowFrame")
    assert row.strip() in compiled["prelude"]
    print(stage.name, "verified official chain, MenuRowFrame owner, td_menu_select and profile")
    return package, row, compiled

old, row0, base = read(before)
new, row1, patched = read(after)
assert old == new and base["icons"] == patched["icons"]
assert (before / "desktop-base.tgskin").read_bytes() == (after / "desktop-base.tgskin").read_bytes()
addition = '"menu_select_multiple": "select", '
for original, updated in [(row0, row1), (base["prelude"], patched["prelude"])]:
    assert addition not in original and updated.count(addition) == 1
    assert updated.replace(addition, "", 1) == original
print("Only menu_select_multiple → select changed in the row and compiled prelude. Icon bytes match.")

def coverage(stage):
    status = int((stage / "coverage.status").read_text())
    report = json.loads((stage / "coverage.json").read_bytes())
    report.pop("seconds")
    assert not report["shadowed_contracts"]
    issues = sorted((i["path"], i["line"], i["name"]) for i in report["done_violations"])
    if status or issues:
        assert status == 1 and issues == [("packages/AuthUI/Sources/AuthUI/Loom/auth.qr.loom", 54, name)
                                          for name in (".color", ".font", "Text")], issues
        print("::warning::" + stage.name + " global coverage failed on auth.qr.loom:54 (.color, .font, Text)")
    return status, report
assert coverage(before) == coverage(after), "skin coverage changed"
print("Global coverage status and findings match before and after.")
PY
