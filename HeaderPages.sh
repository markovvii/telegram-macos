#!/usr/bin/env bash
set -euo pipefail
out="$RUNNER_TEMP/driver"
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
for side in before after; do
  for pane in title searchtags monoforum search cluster search-policy search-editor-policy search-field; do
    run "chat.header.$pane" "$side" || failed=1
  done
  if test "$side" = before;then
    git apply --whitespace=error ../checks/header-pages.patch
    git diff --check
  fi
done
for pane in title searchtags monoforum; do
  for style in day night; do
    tools/loom/loom drive "chat.header.$pane" --"$style" --json > "$out/$pane-$style.json" || failed=1
    head -c 205 "$out/$pane-$style.json"
  done
done
exit "$failed"
