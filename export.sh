#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/results"
bin="$RUNNER_TEMP/qa-cli"
test "$(git rev-parse HEAD)" = "$SOURCE"
test "$(git rev-parse HEAD:packages/Loom)" = "$ENGINE"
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

for stage in before after; do
  if test "$stage" = after; then
    git apply --index ../checks/icon.patch
    git diff --cached --check
    git diff --cached --stat
  fi
  build=$(cd skins && python3 -B - <<'PY'
from pathlib import Path
import pack
errors = pack.check(Path('tdesktop').resolve())
assert not errors, errors
print(pack.app_build())
PY
  )
  test -n "$build"
  tools/loom/loom skin-check skins/tdesktop | tee "$out/check-$stage.log"
  python3 -B skins/pack.py skins/tdesktop --output "$RUNNER_TEMP/$stage.tgskin"
  tools/loom/loom skin-check "$RUNNER_TEMP/$stage.tgskin" --build "$build" | tee "$out/archive-$stage.log"
  dir="$out/$stage"
  mkdir -p "$dir"
  LOOM_SKIN_SOURCE="$PWD/skins/tdesktop" LOOM_SKIN_STRICT=1 LOOM_DEVELOPER_CLI=0 "$bin/loomc-telegram" export-profile "$dir" --prelude-telegram
  test -s "$dir/prelude.loom"
  test -s "$dir/icons.lvt"
  shasum -a 256 "$dir/"{icons.lvt,prelude.loom} "$RUNNER_TEMP/$stage.tgskin"
done
! cmp "$out/before/prelude.loom" "$out/after/prelude.loom"
cmp "$out/before/icons.lvt" "$out/after/icons.lvt"
grep -q -F 'menu_select_multiple' "$out/after/prelude.loom"
