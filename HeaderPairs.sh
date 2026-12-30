#!/usr/bin/env bash
set -euo pipefail
out="$RUNNER_TEMP/driver/headers"
folder=packages/ChatUI/Sources/ChatUI/Loom
run() {
  local screen=$1 log="$out/$2-$1.log" code=0
  "$LOOM_DESKTOP" --test "$folder/$screen.loom" --prelude "$PWD/packages/LoomTelegram/Sources/LoomTelegram/Resources/prelude.loom" --strings "$PWD/Telegram-Mac/en.lproj/Localizable.strings" > "$log" 2>&1 || code=$?
  printf '%s %s exit=%d ' "$2" "$screen" "$code"
  tail -1 "$log"|cut -c1-172
  if test "$code" != 0; then grep -E '\.loom:|error' "$log"|tail -4|cut -c1-192 || true; fi
  return "$code"
}
failed=0
drive() {
  local side=$1
  for pane in title searchtags monoforum; do
    for style in day night; do
      tools/loom/loom drive "chat.header.$pane" --"$style" --json > "$out/$side-$pane-$style.json" || failed=1
    done
  done
}
for side in before after; do
  drive "$side"
  for pane in title searchtags monoforum search cluster search-policy search-editor-policy search-field; do
    TG_RUST_ONLY=0 TG_RUST_UI_PAGES=0 run "chat.header.$pane" "$side-swift" || :
    TG_RUST_ONLY=0 TG_RUST_UI_PAGES=1 run "chat.header.$pane" "$side-rust" || :
  done
  if test "$side" = before;then
    git apply --whitespace=error ../checks/with-fallback.patch
    git diff --check
  fi
done
python3 -B - "$out" <<'PY' || failed=1
from pathlib import Path
import sys, re
folder=Path(sys.argv[1])
logs = sorted(folder.glob('before-*.log'))
assert len(logs)==16
def normalize(p):
    t = p.read_text()
    assert t.strip(), p
    if not re.search(r'\b[1-9][0-9]* passed, 0 failed\b',t):
        assert "test.loom:" in t,(str(p),t[-100:])
    return sorted(re.sub(r"test.loom:[0-9]+", "test.loom:N",l) for l in t.splitlines() if 'test.loom:' in l or 'passed,' in l)
for f in logs:
    a = folder / f.name.replace('before-', 'after-')
    x = normalize(f)
    z = normalize(a)
    print(f.name,"unchanged" if x==z else (set(z)-set(x),set(x)-set(z)))
    assert x==z
import json
for f in sorted(folder.glob('before-*.json')):
    a = folder / f.name.replace('before-', 'after-')
    def shape(path):
        data = json.loads(path.read_text())
        assert data['elements'] and not data['missing']
        findings = data.pop('findings')
        for d in findings:
            d['source'] = re.sub(r'(\.loom|prelude|prelude/chat):[0-9]+:', r'\1:N:', d['source'])
        return (data, sorted(map(lambda d:json.dumps(d, sort_keys=True), findings)))
    x,y=shape(f),shape(a)
    print(f.name,"control tree identical",x[0]==y[0],"same findings",len(x[1]),len(y[1]), x[1]==y[1])
    assert x==y, (x,y)
assert len(list(folder.glob('before-*.json')))==6
PY
focused() {
  local screen=$1 test=$2 log="$out/focused-$1.log"
  TG_RUST_ONLY=0 TG_RUST_UI_PAGES=0 "$LOOM_DESKTOP" --test "$folder/$screen.loom" --prelude "$PWD/packages/LoomTelegram/Sources/LoomTelegram/Resources/prelude.loom" --strings "$PWD/Telegram-Mac/en.lproj/Localizable.strings" --filter "$test" > "$log" 2>&1 || { tail -5 "$log"; return 1; }
  printf 'Focused run for %s ' "$test"
  grep -E '^1 passed, 0 failed' "$log"
}
focused chat.header.title 'the place of the animated topic icon is there only while a topic shows one' || failed=1
focused chat.header.searchtags 'raw tags are measured in the document: emoji, title and count widths' || failed=1
focused chat.header.monoforum 'a single custom-emoji topic keeps its text and actions' || failed=1
exit "$failed"
