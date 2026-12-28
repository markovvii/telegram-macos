#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/results"
for stage in before after; do
  if test "$stage" = after; then
    git apply --index ../checks/icon.patch
    git diff --cached --check
    git diff --cached --stat
  fi
  python3 -B skins/pack.py skins/tdesktop --check
  tools/loom/loom skin-check skins/tdesktop | tee "$out/check-$stage.log"
  python3 -B skins/pack.py skins/tdesktop --output "$RUNNER_TEMP/$stage.tgskin"
  tools/loom/loom skin-check "$RUNNER_TEMP/$stage.tgskin" | tee "$out/archive-$stage.log"
  dir="$out/$stage"
  mkdir -p "$dir"
  LOOM_SKIN_SOURCE="$PWD/skins/tdesktop" LOOM_SKIN_STRICT=1 tools/loom/loom export-profile "$dir" --prelude-telegram
  test -s "$dir/prelude.loom"
  test -s "$dir/icons.lvt"
  shasum -a 256 "$dir/"{icons.lvt,prelude.loom} "$RUNNER_TEMP/$stage.tgskin"
done
! cmp "$out/before/prelude.loom" "$out/after/prelude.loom"
cmp "$out/before/icons.lvt" "$out/after/icons.lvt"
grep -q -F 'menu_select_multiple' "$out/after/prelude.loom"
