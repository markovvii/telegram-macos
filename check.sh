#!/bin/bash
set -euo pipefail
phase=${1:?expected restore, before or after}
out="$RUNNER_TEMP/results"
bin="$(dirname "$LOOM_BIN")"
if [ "$phase" = before ]; then
  test "$(git rev-parse HEAD)" = "$SOURCE"
  test "$(git rev-parse HEAD:packages/Loom)" = "$ENGINE"
  git -c url.https://github.com/.insteadOf=git@github.com: submodule update --init --depth 1 -- packages/Loom
  test "$(git -C packages/Loom rev-parse HEAD)" = "$ENGINE"
  git apply --check ../checks/pager-tests.patch ../checks/pager-prod.patch
  python3 -B tools/lint-skin-coverage --ci > "$out/coverage-before.txt" || cat "$out/coverage-before.txt"
  git apply ../checks/pager-tests.patch
fi
case "$phase" in
  before) ;;
  after) git apply ../checks/pager-prod.patch; git diff --check; git diff --stat ;;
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
tools/loom/loom test packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.search-tabs.loom --json > "$report" 2> "$out/$phase.log" || status=$?
tail -20 "$out/$phase.log" | cut -c1-300
python3 -B - "$report" "$phase" <<'PY'
import json,sys
data=json.load(open(sys.argv[1]))
failures={t['name']:t.get('error') for t in data['tests'] if t.get('error')}
print(sys.argv[2],data['passed'],'passed',data['failed'],'failed',[(k,v[:185]) for k,v in failures.items()][:6])
assert len(data['tests'])==21
assert data['failed']==len(failures)
expected={'Tab wraps in both directions without going through the hidden hashtag pages','Tab follows the displayed order when the hashtag changes in the same search','Tab skips a download tab with no loaded page and tracks a loaded one'}
if sys.argv[2]=='before':assert set(failures)==expected
else: assert not failures
PY
if test "$phase" = after;then test "$status" = 0; fi
if test "$phase" = before;then git apply -R ../checks/pager-tests.patch;git diff --exit-code HEAD;fi
for doc in packages/InputDataUI/Sources/InputDataUI/Loom/ui.section-lifecycle.loom packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.shell.loom;do
  result="$out/$phase-$(basename "$doc").json"
  code=0
  tools/loom/loom test "$doc" --json > "$result" || code=$?
  python3 -B - "$result" "$code" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
errors={t["name"]:t.get("error") for t in d["tests"] if t.get("error")}
print(sys.argv[1],d["passed"],d["failed"],errors)
assert len(d["tests"]) >= (3 if 'section-lifecycle' in sys.argv[1] else 67)
assert int(sys.argv[2])==int(bool(errors))
assert d["failed"]==len(errors)
if errors:
 assert all(name.startswith(("a row date ", "row dates follow ")) for name in errors)
 print("::warning::Existing date assertions failed, comparing both executions below.")
with open(sys.argv[1]+'.summary','w') as f:json.dump([d["passed"],errors],f,sort_keys=True)
PY
  if test "$phase" = after;then diff -u "$out/before-$(basename "$doc").json.summary" "$result.summary";fi
done
if test "$phase" = before;then git apply ../checks/pager-tests.patch;fi
size=0
python3 -B tools/lint-swift-size --ci > "$out/swift-$phase.txt" 2>&1 || size=$?
python3 -B tools/lint-swift-size --json > "$out/swift-$phase.json"
grep -E 'Swift lines|^the total|grew from' "$out/swift-$phase.txt" |head -15
if test "$size" != 0;then test "$size" = 1;grep -Fq 'grew from' "$out/swift-$phase.txt";echo "::warning::Stock size gate is exceeded. The two line reports must match.";fi
