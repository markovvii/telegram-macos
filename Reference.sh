#!/usr/bin/env bash
# No client build. Use the existing release executable and the exact document from the specified revision.
set -euo pipefail
tool=$(cat "$RUNNER_TEMP/loom-screens-path")
base="$RUNNER_TEMP/before"
proof="$RUNNER_TEMP/reference"
mkdir -p "$proof/provenance"
printf '%s\n' "$BEFORE" "$BEFORE" > "$proof/provenance/revisions"
(cd "$base"; sha256sum Telegram libloom_gpui.so) > "$proof/provenance/app.sha256"
if [[ -d "$base/OfficialPages" ]]; then mv "$base/OfficialPages" "$RUNNER_TEMP/before-initial-pages"; fi
mapfile -t matches < <(find "$base" -type f -path "*/Loom/qr.studio.loomb")
test "${#matches[@]}" = 1
dest="${matches[0]}"
test -s "$dest"
cp "$dest" "$RUNNER_TEMP/ref-initial.loomb"
sha256sum "$dest" > "$proof/provenance/initial.sha256"
src="app/packages/QrStudioUI/Sources/QrStudioUI/Loom"
file="packages/QrStudioUI/Sources/QrStudioUI/Loom/qr.studio.loom"
catalog="app/packages/LoomTelegram/Sources/LoomTelegram/Resources/TelegramLibraries.json"
export OLD_CARDS=1
rc=0
for action in large longlink; do
    echo "------------ new QR Studio input for $action"
    python3 -B - "$action" "$file" <<'PY'
from pathlib import Path
import sys,subprocess as sp,os
sys.path.insert(0,"checks")
import LargeCode,TransitionPage
assert sp.check_output(["git","-C","app","rev-parse","HEAD"]).decode().strip()==os.environ["BEFORE"]
action,path=sys.argv[1:]
stock=sp.check_output(["git","-C","app","show","HEAD:"+path]).decode()
assert "app.setCardLink(shareURL())" in stock
prior=LargeCode.fixture(action).split("        sampleMeasure = after(")[0]+"    }\n}\n\n"
a,b=TransitionPage.SOURCE,TransitionPage.ANCHOR
assert stock.count(a)==stock.count(b)==1
text=stock.replace(a,"state contact = nil").replace(b,prior+b)
assert text.replace(prior,"").replace("state contact = nil\n",a+"\n")==stock
(Path("app")/path).write_text(text)
PY
    git -C app diff --check -- "$file"
    git -C app diff -- "$file" > "$proof/provenance/$action.patch"
    if [[ "$action" == stock ]]; then test ! -s "$proof/provenance/stock.patch"; fi
    if ! "$tool" "$src" "$RUNNER_TEMP/ref-arrival-$action" "$RUNNER_TEMP/ref-arrival-cache-$action" "$catalog" > "$proof/provenance/$action.log" 2>&1; then
        tail -40 "$proof/provenance/$action.log" | cut -c1-230
        rc=1
        continue
    fi
    compiled="$RUNNER_TEMP/ref-arrival-$action/qr.studio.loomb"
    test -s "$compiled"
    if cmp -s "$compiled" "$dest"; then
        echo "Unchanged page for $action"
        rc=1
        continue
    fi
    cp "$compiled" "$dest"
    cp "$src/qr.studio.loom" "$(dirname "$dest")/qr.studio.loom"
    cmp "$compiled" "$dest"
    sha256sum "$compiled" "$src/qr.studio.loom" >> "$proof/provenance/document.sha256"
    # Compile the exact document for provenance, without repeating the separate clean-app entry test.
    if [[ "$action" == stock ]]; then continue; fi
    envdir="$RUNNER_TEMP/ref-clean-$action"
    mkdir -m700 -p "$envdir"
    timeout 460 sudo unshare --net --setgid "$(id -g)" --setuid "$(id -u)" -- env -i \
        HOME="$envdir" XDG_RUNTIME_DIR="$envdir" XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8 \
        PATH="/usr/bin:/bin" /usr/bin/python3 -Bu "$PWD/checks/TransitionDriver.py" \
        "$PWD/app" "$base/Telegram" "$RUNNER_TEMP/ref-test-$action" "day-$action" "night-$action" || rc=1
    for theme in day night; do
        if test -d "$RUNNER_TEMP/ref-test-$action/$theme-$action"; then
            mv "$RUNNER_TEMP/ref-test-$action/$theme-$action" "$proof/$theme-$action"
        else
            rc=1
        fi
    done
done
(cd "$base"; sha256sum -c "$proof/provenance/app.sha256")
/usr/bin/python3 -Bu checks/TransitionRead.py "$proof" || rc=1
find "$proof" -name '*.raw' -delete
exit "$rc"
