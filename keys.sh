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
if test "$phase" = after;then
  test "$status" = 0
  for doc in packages/InputDataUI/Sources/InputDataUI/Loom/ui.section-lifecycle.loom packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.shell.loom;do
    tools/loom/loom test "$doc" --json > "$out/$(basename "$doc").json"
    python3 -B -c 'import json,sys;d=json.load(open(sys.argv[1]));print(sys.argv[1],d["passed"],d["failed"]);assert not d["failed"]' "$out/$(basename "$doc").json"
  done
fi
