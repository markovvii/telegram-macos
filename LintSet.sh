#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/lints"
modes="baseline topics checklists header"
checks="deps libraries native-ui platform platform-gates portable postbox screen-registrations skin-branches skin-coverage swift-size"
status=0
for mode in $modes; do
  git diff --exit-code HEAD
  case "$mode" in
    baseline) patches=() ;;
    topics) patches=(../checks/topic-words.patch ../checks/topic-case.patch) ;;
    checklists) patches=(../checks/todo-source.patch ../checks/all-tests.patch) ;;
    header) patches=(../checks/merged30.patch) ;;
  esac
  if (( ${#patches[@]} )); then git apply --whitespace=error "${patches[@]}"; fi
  git diff --check
  git diff --stat
  if [[ "$mode" != header ]]; then python3 -B tools/l10n gen ChatModeTypes --check; fi
  if [[ "$mode" = header ]] && grep -R -F InlineStickerItemLayer packages/ChatHeaderPanels; then exit 1; fi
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
