#!/bin/bash
# Compile the four folders in four states: shipped, fixed, and both with sample input.
set -euo pipefail
work="$1"; checks="$2"
bash rust/app/build.sh > "$work/rust.log" 2>&1 || { tail -40 "$work/rust.log"; exit 1; }
export TELEGRAM_RUST_STANDALONE=1
swift build --package-path packages/LoomTelegram --product loom-screens -j 4 2>&1 | tail -5
tool=$(swift build --package-path packages/LoomTelegram --product loom-screens --show-bin-path)/loom-screens
pages() {
  for p in ChatListUI ChatUI PeerInfoUI FeatureScreensUI; do
    mkdir -p "$work/$1/$p"
    "$tool" "packages/$p/Sources/$p/Loom" "$work/$1/$p" "$work/cache-$1-$p" packages/LoomTelegram/Sources/LoomTelegram/Resources/TelegramLibraries.json 2>&1 | tail -6
  done
  echo "$1: $(find "$work/$1" -name '*.loomb' | wc -l) pages"
}
pages before
git apply --stat --apply "$checks/names.patch"
pages after
python3 -B "$checks/NamesDoc.py" .
pages sample-after
git apply -R "$checks/names.patch"
pages sample-before
