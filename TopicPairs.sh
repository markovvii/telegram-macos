#!/usr/bin/env bash
set -euo pipefail
out="$RUNNER_TEMP/driver/topics"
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
run before || true
run before-topic --filter 'topic row uses the first change' || failed=1
git apply --whitespace=error ../checks/topic-words.patch
git diff --check
run after || true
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
def results(name):
    t = (Path(sys.argv[1]) / (name + ".log")).read_text()
    m = re.search(r'(\d+) passed, (\d+) failed\b', t)
    assert m, (name, t[-300:])
    n, f = map(int, m.groups())
    failures = [re.sub(r'^.*\.loom:\d+ ', '', x) for x in t.splitlines() if 'expectation failed:' in x]
    assert len(failures) == f and n > 0, (m[0], failures)
    return n, failures
before, old = results("before")
after, new = results("after")
known = ("giveaway notices write a thousand", "an approved free post speaks of no payment")
assert len(old) <= 2 and all(msg.startswith(known) for msg in old), old
assert new == old and after == before+1, (old, new, before, after)
print("Same unrelated failure before and after:", old)
PY
exit "$failed"
