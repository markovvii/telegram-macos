#!/usr/bin/env bash
set -euo pipefail
out="$RUNNER_TEMP/driver"
folder=packages/ChatModeTypes/Sources/ChatModeTypes/Loom
doc="$PWD/$folder/chat.service.presentation.loom"
prelude="$PWD/packages/LoomTelegram/Sources/LoomTelegram/Resources/prelude.loom"
strings="$PWD/Telegram-Mac/en.lproj/Localizable.strings"
run() {
  local name=$1 log="$out/$1.log" code=0
  shift
  "$LOOM_DESKTOP" --test "$doc" --prelude "$prelude" --strings "$strings" "$@" > "$log" 2>&1 || code=$?
  printf '%s exit=%d ' "$name" "$code"
  tail -2 "$log"|cut -c1-204
  if test "$code" != 0; then grep -E '\.loom:|error' "$log"|head -6|cut -c1-192 || true; fi
  return "$code"
}
failed=0
run before || failed=1
run before-topic --filter 'topic row uses the first change' || failed=1
git apply --whitespace=error ../checks/source.patch ../checks/test.patch
git diff --check
run after || failed=1
run after-topic --filter 'topic row uses the first change' || failed=1
run after-preview --filter 'topic previews keep the full title' || failed=1
python3 -B - "$out" <<'PY'
from pathlib import Path
import sys, re
def checked(name):
    t = (Path(sys.argv[1]) / (name + ".log")).read_text()
    m = re.search(r'(\d+) passed, 0 failed\b', t)
    assert m, (name, t[-300:])
    return int(m[1])
for k in ["before-topic", "after-topic", "after-preview"]:
    assert checked(k) == 1, k
assert checked("before") > 0 and checked("after") == checked("before")+1
PY
exit "$failed"
