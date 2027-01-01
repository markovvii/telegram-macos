#!/usr/bin/env bash
# No client build. Use the existing release executable and the exact document from the specified revision.
set -euo pipefail
tool=$(cat "$RUNNER_TEMP/loom-screens-path")
base="$RUNNER_TEMP/after"
proof="$RUNNER_TEMP/transition"
mkdir -p "$proof/provenance"
printf '%s\n' "$SAVED_AFTER" "$AFTER" > "$proof/provenance/revisions"
(cd "$base"; sha256sum Telegram libloom_gpui.so) > "$proof/provenance/app.sha256"
if [[ -d "$base/OfficialPages" ]]; then mv "$base/OfficialPages" "$RUNNER_TEMP/after-initial-pages"; fi
mapfile -t matches < <(find "$base" -type f -path "*/Loom/qr.studio.loomb")
test "${#matches[@]}" = 1
dest="${matches[0]}"
test -s "$dest"
cp "$dest" "$RUNNER_TEMP/after-initial.loomb"
sha256sum "$dest" > "$proof/provenance/initial.sha256"
src="candidate/packages/SettingsUI/Sources/SettingsUI/Loom"
file="packages/SettingsUI/Sources/SettingsUI/Loom/qr.studio.loom"
catalog="candidate/packages/LoomTelegram/Sources/LoomTelegram/Resources/TelegramLibraries.json"
sha256sum "$src/qr.code.loom" > "$proof/provenance/code.sha256"
rc=0
for action in stock share saveImage copyImage copyLink large longlink; do
    echo "------------ new QR Studio input for $action"
    python3 -B checks/TransitionPage.py candidate "$action"
    git -C candidate diff --check -- "$file"
    git -C candidate diff -- "$file" > "$proof/provenance/$action.patch"
    if [[ "$action" == stock ]]; then test ! -s "$proof/provenance/stock.patch"; fi
    if ! "$tool" "$src" "$RUNNER_TEMP/arrival-$action" "$RUNNER_TEMP/arrival-cache-$action" "$catalog" > "$proof/provenance/$action.log" 2>&1; then
        tail -40 "$proof/provenance/$action.log" | cut -c1-230
        rc=1
        continue
    fi
    compiled="$RUNNER_TEMP/arrival-$action/qr.studio.loomb"
    test -s "$compiled"
    if cmp -s "$compiled" "$dest"; then
        echo "Unchanged page for $action"
        rc=1
        continue
    fi
    parent=$(dirname "$dest")
    # Some packages keep library sources together with the compiled screen.
    if [[ -s "$parent/qr.code.loom" ]]; then
        cp "$src/qr.code.loom" "$parent/qr.code.loom"
        cmp "$src/qr.code.loom" "$parent/qr.code.loom"
    fi
    if [[ -s "$parent/qr.code.loomb" ]]; then
        helper="$RUNNER_TEMP/arrival-$action/qr.code.loomb"
        test -s "$helper"
        cp "$helper" "$parent/qr.code.loomb"
        cmp "$helper" "$parent/qr.code.loomb"
        sha256sum "$helper" >> "$proof/provenance/compiled-helper.sha256"
    fi
    cp "$compiled" "$dest"
    cp "$src/qr.studio.loom" "$(dirname "$dest")/qr.studio.loom"
    cmp "$compiled" "$dest"
    sha256sum "$compiled" "$src/qr.studio.loom" >> "$proof/provenance/document.sha256"
    # Compile the exact document for provenance, without repeating the separate clean-app entry test.
    if [[ "$action" == stock ]]; then continue; fi
    envdir="$RUNNER_TEMP/clean-$action"
    mkdir -m700 -p "$envdir"
    timeout 460 sudo unshare --net --setgid "$(id -g)" --setuid "$(id -u)" -- env -i \
        HOME="$envdir" XDG_RUNTIME_DIR="$envdir" XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8 \
        PATH="/usr/bin:/bin" /usr/bin/python3 -Bu "$PWD/checks/TransitionDriver.py" \
        "$PWD/candidate" "$base/Telegram" "$RUNNER_TEMP/test-$action" "day-$action" "night-$action" || rc=1
    for theme in day night; do
        if test -d "$RUNNER_TEMP/test-$action/$theme-$action"; then
            mv "$RUNNER_TEMP/test-$action/$theme-$action" "$proof/$theme-$action"
        else
            rc=1
        fi
    done
done
(cd "$base"; sha256sum -c "$proof/provenance/app.sha256")
/usr/bin/python3 -Bu checks/TransitionRead.py "$proof" || rc=1
find "$proof" -name '*.raw' -delete
exit "$rc"
