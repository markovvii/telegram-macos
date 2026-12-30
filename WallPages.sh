#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/driver/appearance"
prelude="$PWD/packages/LoomTelegram/Sources/LoomTelegram/Resources/prelude.loom"
strings="$PWD/Telegram-Mac/en.lproj/Localizable.strings"
f="$PWD/packages/SettingsUI/Sources/SettingsUI/Loom"
g="$PWD/packages/FeatureScreensUI/Sources/FeatureScreensUI/Loom"
failed=0
run() {
  local where=$1 which=$2 tag=$3 rc=0 log="$out/$3-$2.log"
  shift 3
  "$LOOM_DESKTOP" --test "$where/$which.loom" --prelude "$prelude" --strings "$strings" "$@" > "$log" 2>&1 || rc=$?
  printf '%s %s exit=%d ' "$tag" "$which" "$rc"
  tail -1 "$log"|cut -c1-168
  if test "$rc" != 0; then grep -E '\.loom:|error' "$log" | head -8 | cut -c1-220 || :; fi
  return "$rc"
}
for side in before after; do
  for mode in 0 1; do
    export TG_RUST_ONLY=0 TG_RUST_UI_PAGES=$mode
    for target in settings.appearance settings.root; do
      run "$f" "$target" "$side-$mode" || :
    done
    for target in wallpaper.picker wallpaper.preview widget.appearance widget.appicon; do
      run "$g" "$target" "$side-$mode" || :
    done
    run "$f" settings.appearance "$side-loading-$mode" --filter "loading keeps the preview skeleton" || failed=1
    if test "$side" = after;then
        run "$f" settings.appearance "$side-ready-$mode" --filter "the chat background picker opens" || failed=1
    fi
    for style in day night; do
        tools/loom/loom drive settings.appearance --"$style" --json > "$out/$side-$mode-$style.json" || failed=1
    done
  done
  if test "$side" = before; then
    git apply --whitespace=error ../checks/wallpaper-test.patch
    for mode in 0 1;do
        export TG_RUST_ONLY=0 TG_RUST_UI_PAGES=$mode
        if run "$f" settings.appearance "unfixed-$mode" --filter "the chat background picker opens"; then failed=1;fi
        grep -Fq 'expectation failed:' "$out/unfixed-$mode-settings.appearance.log" || failed=1
    done
    git apply --reverse --whitespace=error ../checks/wallpaper-test.patch
    git apply --whitespace=error ../checks/wallpaper.patch
    git diff --check
  fi
done
git apply --reverse --whitespace=error ../checks/wallpaper.patch
git diff --exit-code HEAD -- packages/SettingsUI
python3 -B - "$out" <<'PY' || failed=1
from pathlib import Path
import json,re,sys
folder=Path(sys.argv[1])
def result(p):
    t=p.read_text()
    m=re.search(r'(\d+) passed, (\d+) failed\b',t)
    assert m, (p,t[-165:])
    n,e=map(int,m.groups())
    failures=sorted(re.sub(r'^.*\.loom:\d+ ', '',line) for line in t.splitlines() if 'expectation failed:' in line)
    assert len(failures)==e
    return n,failures
logs=sorted(folder.glob('before-[01]-*.log'))
assert len(logs)==12
for a in logs:
    b=folder / a.name.replace('before-', 'after-')
    n,x=result(a)
    k,y=result(b)
    print(a.name, (n,len(x)),(k,len(y)))
    assert n>0 and x==y and k==n+int("settings.appearance" in a.name),(a,x,y)
for a in sorted(folder.glob('before-*.json')):
    b=folder / a.name.replace('before-', 'after-')
    def shape(p):
        d=json.loads(p.read_text())
        assert d["elements"] and not d["missing"]
        for f in d.get("findings",[]):
            f["source"]=re.sub(r'(\.loom|prelude|prelude/chat):[0-9]+:',r'\1:N:',f["source"])
        return d
    assert shape(a)==shape(b),a
    print(a.name,"stable")
PY
exit "$failed"
