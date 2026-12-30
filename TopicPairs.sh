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
testdoc="$folder/chat.service.presentation.test.loom"
run before || true
run before-topic --filter 'topic row uses the first change' || failed=1
git apply --whitespace=error ../checks/regression.patch
if run original --filter 'the topic icon stays'; then exit 1;fi
grep -Fq 'expectation failed:' "$out/original.log"
git apply --whitespace=error ../checks/production.patch
git diff --check
git diff --binary --abbrev=9 | cmp - ../checks/history.patch
run after || true
run after-topic --filter 'topic row uses the first change' || failed=1
run after-collision --filter 'the topic icon stays' || failed=1
python3 -B - "$strings" "$testdoc" "$out" <<'PY'
from pathlib import Path
import sys
language,tests,folder=map(Path,sys.argv[1:])
text=language.read_text(encoding="utf-16")
for opt in ("reverse","omitted"):
    s=text
    for key,template in [('Created','%2$@ by %1$@' if opt=='reverse' else '%2$@'),('Edited','%2$@ by %1$@' if opt=='reverse' else '%1$@')]:
        line,=[v for v in s.splitlines() if v.startswith('"Chat.Service.Group.Topic'+key+'.Icon" = ')]
        s=s.replace(line,line.split(' = ')[0]+' = "'+template+'";')
    (folder/(opt+".strings")).write_text(s,encoding="utf-16")
extra=r'''
test "icon argument appears before the author and after the matching title" {
    handle("topic", args: [["created": false, "author": "~~7~~", "byAccount": false, "changes": [["kind": "icon", "value": "7"]]]])
    expect(state("output").text == "~~7~~ by ~~7~~" && state("output").iconStart == 0)
    handle("topic", args: [["created": true, "title": "🔼 ~~7~~", "icon": "7"]])
    expect(state("output").text == "🔼 ~~7~~ by ~~7~~")
    expect(state("output").iconStart == 12 && state("output").iconLength == 5)
}

test "only the name remains if the icon argument is absent" {
    handle("topic", args: [["created": false, "author": "~~7~~", "byAccount": false, "changes": [["kind": "icon", "value": "7"]]]])
    expect(state("output").text == "~~7~~" && state("output").iconStart == nil && state("output").iconLength == nil)
    handle("topic", args: [["created": true, "title": "~~7~~", "icon": "7"]])
    expect(state("output").text == "~~7~~" && state("output").iconStart == nil)
}
'''
with tests.open("a") as out:
    out.write(extra)
PY
original="$strings"
strings="$out/reverse.strings"
run reversed --filter 'icon argument appears before' || failed=1
strings="$out/omitted.strings"
run omitted --filter 'only the name remains' || failed=1
strings="$original"
git restore --worktree -- "$testdoc"
git apply --reverse --whitespace=error ../checks/production.patch
git diff --exit-code HEAD
python3 -B - "$out" <<'PY'
from pathlib import Path
import sys, re
def checked(name):
    t = (Path(sys.argv[1]) / (name + ".log")).read_text()
    m = re.search(r'(\d+) passed, 0 failed\b', t)
    assert m, (name, t[-300:])
    return int(m[1])
for k in ["before-topic", "after-topic", "after-collision", "reversed", "omitted"]:
    assert checked(k) == 1, k
def results(name):
    t = (Path(sys.argv[1]) / (name + ".log")).read_text()
    m = re.search(r'(\d+) passed, (\d+) failed\b', t)
    assert m, (name, t[-300:])
    n, f = map(int, m.groups())
    failures = [re.sub(r'^.*\.loom:\d+ ', '', x) for x in t.splitlines() if 'expectation failed:' in x]
    assert len(failures) == f and (n > 0 or name == 'original'), (m[0], failures)
    return n, failures
before, old = results("before")
count, regression=results("original")
assert count == 0 and len(regression)==1 and "iconStart is 6, expected 34" in regression[0]
after, new = results("after")
known = ("giveaway notices write a thousand", "an approved free post speaks of no payment")
assert len(old) <= 2 and all(msg.startswith(known) for msg in old), old
assert new == old and after == before+1, (old, new, before, after)
print("Same unrelated failure before and after:", old)
PY
exit "$failed"
