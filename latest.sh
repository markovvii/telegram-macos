set -euo pipefail
logs="$RUNNER_TEMP/driver"
source=packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.search-tabs.loom
run() {
  local section="$1" file="$2"
  local result="$logs/$section.log"
  local status=0
  "$LOOM_DESKTOP" --test "$file" --prelude "$PWD/packages/LoomTelegram/Sources/LoomTelegram/Resources/prelude.loom" --strings "$PWD/Telegram-Mac/en.lproj/Localizable.strings" > "$result" 2>&1 || status=$?
  printf '%s exit=%s\n' "$section" "$status"
  tail -18 "$result" |cut -c1-234
  return "$status"
}
base=packages/ChatListUI/Sources/ChatListUI/Loom
run original "$source"
run original-shell "$base/chatlist.shell.loom" || test $? = 1
git apply ../checks/pager-focus.patch
run merged "$source"
grep -F '21 passed, 0 failed' "$logs/merged.log"
run merged-shell "$base/chatlist.shell.loom" || test $? = 1
grep -E 'passed,|chatlist.shell.test.loom:' "$logs/original-shell.log" > "$logs/before-shell.txt"
grep -E 'passed,|chatlist.shell.test.loom:' "$logs/merged-shell.log" > "$logs/after-shell.txt"
diff -u "$logs/before-shell.txt" "$logs/after-shell.txt"
run sections packages/InputDataUI/Sources/InputDataUI/Loom/ui.section-lifecycle.loom
p=${source%.loom}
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

run missing "$source"
grep -F '23 passed, 0 failed' "$logs/missing.log"
git restore --source HEAD --worktree -- "$p.test.loom"
git apply --include='*chatlist.search-tabs.test.loom' ../checks/pager-focus.patch
mkdir -p "$RUNNER_TEMP/fixture"
cat > "$RUNNER_TEMP/fixture/parts.loom" <<'DOC_END'
state parts = nil
state received = nil

on readDate(seconds, zone) {
    parts = zone == nil ? dateParts(seconds) : dateParts(seconds, zone)
}

on receive(value) {
    received = value
}

Text(text: str(received))
DOC_END
cat > "$RUNNER_TEMP/fixture/parts.test.loom" <<'TEST_END'
test "control - a UTC date computed by the document" {
    handle("readDate", args: [1767222000, "UTC"])
    expect(state("parts").tzOffset == 0)
    handle("receive", args: [state("parts").year])
    expect(state("received") == 2025)
}

test "control - the same instant in Kathmandu in the document" {
    handle("readDate", args: [1767222000, "Asia/Kathmandu"])
    expect(state("parts").year == 2026)
    expect(state("parts").minute == 45)
    handle("receive", args: [state("parts").tzOffset])
    expect(state("received") == 20700)
}

test "argument - the same UTC year computed by the test" {
    handle("receive", args: [dateParts(1767222000, "UTC").year])
    expect(state("received") == 2025)
}

test "argument - the same Kathmandu offset computed by the test" {
    handle("receive", args: [dateParts(1767222000, "Asia/Kathmandu").tzOffset])
    expect(state("received") == 20700)
}

test "argument - subtract the local offset before dispatch" {
    handle("readDate", args: [1767222000, nil])
    expect(state("parts").tzOffset != nil)
    handle("receive", args: [1767222000 - dateParts(1767222000).tzOffset])
    expect(state("received") == 1767222000 - state("parts").tzOffset)
}

test "expect - read a year without calling a handler" {
    expect(dateParts(1767222000, "Asia/Kathmandu").year == 2026)
}
TEST_END
for z in UTC Asia/Kathmandu;do
  TZ="$z" LOOM_TIMEZONE="$z" run "parts-${z##*/}" "$RUNNER_TEMP/fixture/parts.loom" || test $? = 1
done
