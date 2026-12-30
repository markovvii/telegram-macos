#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/lints"
modes="baseline topic speaker jumps header combined"
checks="deps libraries native-ui platform platform-gates portable postbox screen-registrations skin-branches skin-coverage swift-size"
status=0
for mode in $modes; do
  git diff --exit-code HEAD
  case "$mode" in
    baseline) patches=() ;;
    topic) patches=(../checks/ranges.patch) ;;
    speaker) patches=(../checks/shape-spoken.patch) ;;
    jumps) patches=(../checks/jump.patch) ;;
    header) patches=(../checks/header.patch) ;;
    combined) patches=(../checks/{ranges,shape-spoken,jump,header}.patch) ;;
  esac
  if (( ${#patches[@]} )); then git apply --whitespace=error "${patches[@]}"; fi
  git diff --check
  git diff --stat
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
