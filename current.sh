#!/bin/bash
set -euo pipefail
phase=${1:?expected restore, before or after}
out="$RUNNER_TEMP/results"
bin="$RUNNER_TEMP/qa-cli"
sdk="$GITHUB_WORKSPACE/sdk"
if [ "$phase" = restore ]; then
  test "$(uname -m)" = x86_64
  test "$(git rev-parse HEAD)" = "$SOURCE"
  test "$(git -C "$sdk" rev-parse HEAD)" = "$CLI_SOURCE"
  test "$(git -C "$sdk" rev-parse HEAD:packages/Loom)" = "$ENGINE"
  test "$(git rev-parse HEAD:packages/Loom)" = "$ENGINE"
  for path in packages/LoomTelegramCLI packages/LoomTelegram/Package.swift packages/BoundedInflate tools/loom/loom; do
    test "$(git rev-parse "HEAD:$path")" = "$(git -C "$sdk" rev-parse "HEAD:$path")"
  done
  diff -ru "$sdk/packages/TelegramRust" packages/TelegramRust > "$out/telegram.diff" || test "$?" -eq 1
  python3 -B - "$out/telegram.diff" <<'PY'
from pathlib import Path
import sys
a = Path(sys.argv[1]).read_text().splitlines()
assert len([l for l in a if l.startswith('diff ')]) == 1
assert [l for l in a if l.startswith(('+','-')) and not l.startswith(('+++','---'))] == [
  '+TELEGRAM_RUST_ANSWER(telegram_h264_configuration);',
  '+TELEGRAM_RUST_ANSWER(telegram_h264_sample);']
PY
  git -c url.https://github.com/.insteadOf=git@github.com: submodule update --init --depth 1 -- packages/Loom
  test "$(git -C packages/Loom rev-parse HEAD)" = "$ENGINE"
  git apply --check ../checks/currenttest.patch ../checks/current.patch ../checks/currentdocs.patch
  python3 -B tools/lint-skin-coverage --ci > "$out/coverage-before.txt" || cat "$out/coverage-before.txt"
  git apply ../checks/currenttest.patch
  for x in /Applications/Xcode_26.4.1.app /Applications/Xcode_26.4.app; do
    if [ -d "$x" ]; then sudo xcode-select --switch "$x"; break; fi
  done
  { xcodebuild -version; swift --version; sw_vers; } | tee "$out/toolchain.txt"
  grep -q '^Build version 17E202$' "$out/toolchain.txt"
  mkdir -p "$sdk/rust/app/build" rust/app/build
  cp "$bin/libloom_bridge.dylib" "$sdk/rust/app/build/"
  cp "$bin/libloom_bridge.dylib" rust/app/build/
  args=(--package-path "$sdk/packages/PlatformServices" --scratch-path "$RUNNER_TEMP/platform"
        -c debug --disable-automatic-resolution --disable-sandbox --build-system native)
  swift build -j 3 "${args[@]}" -Xswiftc -gnone -Xswiftc -DLOOM_DIAGNOSTICS \
    -Xswiftc -target -Xswiftc x86_64-apple-macosx14.0 -Xlinker -rpath -Xlinker "$bin" \
    --product PlatformServices 2>&1 | tee "$out/platform.txt"
  build=$(swift build "${args[@]}" --show-bin-path)
  cp "$build/libPlatformServices.dylib" "$bin/"
  otool -L "$bin/loomc-telegram" "$bin/libPlatformServices.dylib" | tee "$out/dependencies.txt"
  while read -r lib; do
    case "$lib" in
      @rpath/libswift*) continue ;;
      @rpath/*.dylib) test -f "$bin/${lib#@rpath/}" || { echo "Missing $lib"; exit 1; } ;;
    esac
  done < <(awk '{print $1}' "$out/dependencies.txt")
  COPYFILE_DISABLE=1 tar -czf "$RUNNER_TEMP/restored.tgz" -C "$bin" .
  echo "LOOM_BIN=$bin/loomc-telegram" >> "$GITHUB_ENV"
  exit 0
fi
case "$phase" in
  before) ;;
  after) git apply ../checks/current.patch ../checks/currentdocs.patch; git diff --check; git diff --stat ;;
  *) exit 2 ;;
esac
test "$(tools/loom/loom --print-bin-path)" = "$bin/loomc-telegram"
# The SwiftPM bundle contains a copy of the prelude and the families and modules.
# Supply this checkout's resources, including the edited contract in the second run.
python3 -B - "$bin" <<'PY'
from pathlib import Path
import shutil, sys
source = Path("packages/LoomTelegram/Sources/LoomTelegram/Resources")
files = list(Path(sys.argv[1]).rglob("TelegramLibraries.json"))
assert len(files) == 1, files
target = files[0].parent
for src in source.rglob("*"):
    if not src.is_file(): continue
    dst = target / src.relative_to(source)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    assert src.read_bytes() == dst.read_bytes()
print("LoomTelegram resources", target)
PY
report="$out/$phase.json"
status=0
tools/loom/loom test share.modal --json > "$report" 2> "$out/$phase.log" || status=$?
tail -20 "$out/$phase.log" | cut -c1-300
echo "test share.modal exit $status"
python3 -B ../checks/verify.py "$report" "$phase"
if [ "$phase" = after ]; then test "$status" = 0; fi
