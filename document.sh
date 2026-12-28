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
was=0
run before "$source" || was=$?
git apply ../checks/pager-prod.patch
run after "$source"
test "$was" = 1
grep 'Tab wraps in both directions' "$logs/before.log"
grep 'Tab follows the displayed order' "$logs/before.log"
grep 'Tab skips a download tab' "$logs/before.log"
run sections packages/InputDataUI/Sources/InputDataUI/Loom/ui.section-lifecycle.loom
run shell packages/ChatListUI/Sources/ChatListUI/Loom/chatlist.shell.loom
