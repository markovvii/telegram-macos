#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/lints"
modes="baseline history marks jumps header wallpaper combined"
checks="deps libraries native-ui platform platform-gates portable postbox screen-registrations skin-branches skin-coverage swift-size"
status=0
for mode in $modes; do
  git diff --exit-code HEAD
  case "$mode" in
    baseline) patches=() ;;
    history) patches=(../checks/history.patch) ;;
    marks) patches=(../checks/marks.patch) ;;
    jumps) patches=(../checks/dock.patch) ;;
    header) patches=(../checks/with-fallback.patch) ;;
    wallpaper) patches=(../checks/wallpaper.patch) ;;
    combined) patches=(../checks/{history,marks,dock,with-fallback,wallpaper}.patch) ;;
  esac
  if (( ${#patches[@]} )); then git apply --whitespace=error "${patches[@]}"; fi
  git diff --check
  git diff --stat
  target=packages/SettingsUI/Sources
  {
    echo "$mode"
    git grep -lE '^import (LoomCore|LoomUI)' -- "$target" | wc -l
    git grep -lE '^import LoomUI' -- "$target" | wc -l
    git grep -lE '^import LoomCore' -- "$target" | wc -l
    git grep -nE '^import (LoomCore|LoomUI)|LoomView' -- "$target/SettingsUI/AppearanceAssets.swift"
  } | tee "$out/$mode-imports.log"
  python3 -B tools/l10n gen ChatModeTypes --check
  if [[ "$mode" != baseline ]]; then
    git diff --numstat -- '*.swift' | awk '{added+=$1;removed+=$2}END{print "Added",added,"removed",removed; exit (added>removed)}'
  fi
  for tool in $checks; do
    f="$out/$mode-$tool.txt"
    code=0
    python3 -B "tools/lint-$tool" --ci >"$f" 2>&1 || code=$?
    printf '%s %s exit=%d ' "$mode" "$tool" "$code"
    head -1 "$f" | cut -c1-166
    echo "$code" > "$out/$mode-$tool.status"
    if (( code )); then
      sed -n '1,10p' "$f" | cut -c1-180
      if [[ "$mode" != baseline ]]; then
        cmp "$out/baseline-$tool.status" "$out/$mode-$tool.status" || status=1
        diff -u "$out/baseline-$tool.txt" "$f" || status=1
      fi
    fi
  done
  if (( ${#patches[@]} )); then git apply --reverse --whitespace=error "${patches[@]}"; fi
done
git diff --exit-code HEAD
exit "$status"
