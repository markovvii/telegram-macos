#!/usr/bin/env bash
set -euo pipefail
(cd app && python3 -B ../checks/Restore9756.py && bash rust/app/build.sh > /dev/null)
export TELEGRAM_RUST_STANDALONE=1
swift build --package-path app/packages/LoomTelegram --product loom-screens -j 4 2>&1 | tail -10
tool="$(swift build --package-path app/packages/LoomTelegram --product loom-screens --show-bin-path)/loom-screens"
test -x "$tool"
printf '%s\n' "$tool" > "$RUNNER_TEMP/loom-screens-path"
