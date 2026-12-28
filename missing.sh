#!/bin/bash
set -euo pipefail
test "$(git rev-parse HEAD)" = 48b775cb5a1384d91b5213a172dfaf0bb8206fd6
test "$(git rev-parse HEAD:packages/Loom)" = eb419aab9d9907d425eee6917af8a0c55b2717fb
export LOOM_DEVELOPER_CLI=1 LOOM_CLI_NO_BUILD=1
bin="$RUNNER_TEMP/rust"
out="$RUNNER_TEMP/proof"
mkdir -p "$out"
p=packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.search-tabs
cat >> "$p.test.loom" <<'EOT'

test "Both directions still select a visible filter after the last download disappears" {
    handle("configureTabs", args: [["hasDownloads": true, "selected": "-3"]])
    expect(selected == "-3")
    handle("configureTabs", args: [["hasDownloads": false, "selected": "-3"]])
    expect(selected == "")
    handle("moveTab", args: [false, ["-4", "-3", "-2", "-1"], 1])
    expectEvent("selectPage", args: [0], count: 1)
    handle("moveTab", args: [true, ["-4", "-3", "-2", "-1"], 1])
    expectEvent("selectPage", args: [3], count: 1)
    expectEvent("selectPage", args: [1], count: 0)
}
test "No keyboard selection when no search filter has a page" {
    handle("configureTabs", args: [["selected": "-4"]])
    handle("moveTab", args: [true, ["-6", "-7"], 0])
    handle("moveTab", args: [false, [], 0])
    expectEvent("selectPage", count: 0)
}

EOT
export DYLD_LIBRARY_PATH="$bin" DYLD_FALLBACK_LIBRARY_PATH="$bin:/usr/lib"
result=0
"$bin/loomc-telegram" test "$p.loom" --json > "$out/filters.json" 2> "$out/filters.err" || result=$?
tail -14 "$out/filters.err"
python3 -B - "$out/filters.json" <<'PY'
import json,sys
report=json.load(open(sys.argv[1]))
for t in report['tests']:
    if t.get('error'): print(t['name'],t['error'][:186])
print(report['passed'],report['failed'])
assert (report['passed'],report['failed']) == (23,0)
PY
test "$result" = 0
