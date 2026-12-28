#!/bin/bash
set -euo pipefail
phase=${1:?expected restore, before or after}
out="$RUNNER_TEMP/results"
bin="$RUNNER_TEMP/qa-cli"
if [ "$phase" = before ]; then
  test "$(git rev-parse HEAD)" = "$SOURCE"
  test "$(git rev-parse HEAD:packages/Loom)" = "$ENGINE"
  git -c url.https://github.com/.insteadOf=git@github.com: submodule update --init --depth 1 -- packages/Loom
  test "$(git -C packages/Loom rev-parse HEAD)" = "$ENGINE"
  git apply --check ../checks/expect.patch ../checks/logic.patch
  python3 -B tools/lint-skin-coverage --ci > "$out/coverage-before.txt" || cat "$out/coverage-before.txt"
  git apply ../checks/expect.patch
fi
case "$phase" in
  before) ;;
  after) git apply ../checks/logic.patch; git diff --check; git diff --stat ;;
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
tools/loom/loom test packages/InputDataUI/Sources/InputDataUI/Loom/ui.section-lifecycle.loom --json > "$report" 2> "$out/$phase.log" || status=$?
tail -20 "$out/$phase.log" | cut -c1-300
echo "test packages/InputDataUI/Sources/InputDataUI/Loom/ui.section-lifecycle.loom exit $status"
python3 -B ../checks/visible.py "$report" "$phase"
if [ "$phase" = after ]; then test "$status" = 0; fi

if [ "$phase" = after ]; then
 tools/loom/loom test packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.search-tabs.loom --json > "$out/search.json"
 python3 -B ../checks/visible.py "$out/search.json" search
else
  status=0
  tools/loom/loom test packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.search-tabs.loom --json > "$out/search-before.json" 2> "$out/search-before.log" || status=$?
  test "$status" != 0
  python3 -B ../checks/visible.py "$out/search-before.json" search-before
fi
