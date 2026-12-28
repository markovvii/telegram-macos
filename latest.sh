#!/bin/bash
set -euo pipefail

doc=packages/FeatureScreensUI/Sources/FeatureScreensUI/Loom/share.modal.loom
catalog=packages/LoomTelegram/Sources/LoomTelegram/Resources/TelegramLibraries.json
out="$RUNNER_TEMP/screens"

if [ "$1" = compile ]; then
  test "$(git -C app rev-parse HEAD)" = "$SOURCE"
  test "$(git -C app rev-parse HEAD:packages/Loom)" = "$ENGINE"
  cli="$RUNNER_TEMP/qa-cli"
  work="$RUNNER_TEMP/input"
  mkdir -p "$work/$(dirname "$doc")" "$work/$(dirname "$catalog")"
  cp -R "app/$(dirname "$doc")/." "$work/$(dirname "$doc")/"
  cp -R "app/$(dirname "$catalog")/." "$work/$(dirname "$catalog")/"
  for label in before after; do
    if [ "$label" = before ]; then
      expected=6b5f41005caa96ce4295ce83157e1b3e4df09dbd
    else
      git -C "$work" apply --include="$doc" --include="$catalog" "$PWD/checks/recent.patch" "$PWD/checks/recentdocs.patch"
      expected=13451382123e7976df713d180e05b12aee56d6de
    fi
    test "$(git hash-object "$work/$doc")" = "$expected"
    python3 -B - "$cli" "$work/$catalog" <<'PY'
from pathlib import Path
import shutil, sys
cli, catalog = map(Path, sys.argv[1:])
[installed] = list(cli.rglob(catalog.name))
shutil.copytree(catalog.parent, installed.parent, dirs_exist_ok=True)
assert installed.read_bytes() == catalog.read_bytes()
PY
    mkdir -p "$out/$label"
    cp "$work/$doc" "$out/$label/share.modal.loom"
    "$cli/loomc-telegram" "$work/$doc" --prelude-telegram -o "$out/$label/share.modal.loomb"
    test -s "$out/$label/share.modal.loomb"
  done
  if cmp -s "$out/before/share.modal.loomb" "$out/after/share.modal.loomb"; then exit 1; fi
  (cd "$out" && shasum -a 256 */share.modal.loom* | tee checksums.txt)
  exit
fi

test "$1" = sample
(cd "$out" && sha256sum -c checksums.txt)
unset WAYLAND_DISPLAY
for LABEL in before after; do
  export LABEL XDG_RUNTIME_DIR="$RUNNER_TEMP/desktop-$LABEL"
  app="$RUNNER_TEMP/build-$LABEL"
  report="$RUNNER_TEMP/keys/$LABEL"
  mkdir -m700 -p "$app" "$report" "$XDG_RUNTIME_DIR"
  tar --zstd -xf "$RUNNER_TEMP/archive/$LABEL.tar.zst" --no-same-owner -C "$app"
  test -x "$app/Telegram"
  LD_LIBRARY_PATH="$app" ldd "$app/Telegram" > "$RUNNER_TEMP/ldd"
  if grep 'not found' "$RUNNER_TEMP/ldd"; then exit 1; fi
  base="$app/FeatureScreensUI_FeatureScreensUI.bundle/Loom/share.modal"
  if [ "$LABEL" = before ]; then
    prev=de3e4cb4740e10f62abd293cf760ff641e1f3ef6
  else
    prev=b881194a0887b7190c7534c97eeb1d73c75af9d7
  fi
  test "$(git hash-object "$base.loom")" = "$prev"
  test "$(find "$app" -name share.modal.loomb -print)" = "$base.loomb"
  test -s "$base.loomb"
  sha256sum "$app/Telegram" "$base.loom" "$base.loomb" | tee "$report/original.txt"
  if cmp -s "$out/$LABEL/share.modal.loomb" "$base.loomb"; then exit 1; fi
  cp "$out/$LABEL/share.modal."{loom,loomb} "$(dirname "$base")/"
  sha256sum "$app/Telegram" "$base.loom" "$base.loomb" | tee "$report/current.txt"

  # Watch the real resource without tracing or delaying Telegram's input thread.
  LC_ALL=C stdbuf -oL inotifywait -m -e open,access,close_nowrite --format '%e' "$base.loomb" 2> "$RUNNER_TEMP/watcher" > >(
    while read -r event; do printf '%s %s\n' "${EPOCHREALTIME/./}" "$event"; done > "$report/resource.txt"
  ) &
  watcher=$!
  trap 'kill "$watcher" 2>/dev/null || true' EXIT
  for i in {1..100}; do
    if grep -q 'Watches established' "$RUNNER_TEMP/watcher"; then break; fi
    sleep 0.05
  done
  kill -0 "$watcher"
  grep -q 'Watches established' "$RUNNER_TEMP/watcher"
  xvfb-run -a -s '-screen 0 1280x900x24 -nolisten tcp' dbus-run-session -- /usr/bin/python3 -Bu paired.py "$app/Telegram" "$report"
  kill "$watcher"
  wait "$watcher" || true
  trap - EXIT
  sha256sum -c "$report/current.txt"
  python3 -B - "$report" <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
reads = [int(t) for t, e in (l.split() for l in (root/'resource.txt').read_text().splitlines()) if e == 'ACCESS']
events = [json.loads(l) for l in (root/'events.jsonl').read_text().splitlines()]
start = next(e['at'] for e in events if e.get('mode') == 'seed')
cases = [e for e in events if e['event'] == 'pass']
assert len(cases) == 6
for e in cases:
    stop = e['at']
    hits = [t for t in reads if start < t <= stop]
    print('share.modal.loomb read', e['case'], hits, flush=True)
    assert hits, e['case']
    start = stop
PY
done
