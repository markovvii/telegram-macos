#!/usr/bin/env bash
# The release executables and desktop libraries stay byte-identical.
set -euo pipefail
proof="$RUNNER_TEMP/proof"
mkdir -p "$proof/summary"
printf '%s %s %s %s\n' "$BEFORE" "$SAVED_AFTER" "$AFTER" "$IOS" > "$proof/summary/revisions"
tool=$(cat "$RUNNER_TEMP/loom-screens-path")
test -x "$tool"
rc=0
for side in before after; do
    if [[ "$side" == before ]]; then repo=app; package=QrStudioUI; else repo=candidate; package=SettingsUI; fi
    base="$RUNNER_TEMP/$side"
    (cd "$base"; sha256sum Telegram libloom_gpui.so) > "$proof/summary/$side.sha256"
    src="$repo/packages/$package/Sources/$package/Loom"
    catalog="$repo/packages/LoomTelegram/Sources/LoomTelegram/Resources/TelegramLibraries.json"
    # The precompiled theme cache belongs to the original sample document.
    if [[ -d "$base/OfficialPages" ]]; then mv "$base/OfficialPages" "$RUNNER_TEMP/$side-initial-pages"; fi
    mapfile -t matches < <(find "$base" -type f -path "*/Loom/qr.studio.loomb")
    test "${#matches[@]}" = 1
    dest="${matches[0]}"
    test -s "$dest"
    if [[ ! -s "$RUNNER_TEMP/$side-initial.loomb" ]]; then cp "$dest" "$RUNNER_TEMP/$side-initial.loomb"; fi
    sha256sum "$RUNNER_TEMP/$side-initial.loomb" > "$proof/summary/$side-pages.sha256"
    for mode in empty edges waves; do
        echo "------------ $side $mode"
        name="$side-$mode"
        python3 -B checks/ProofPage.py "$repo" "$package" "$mode"
        file="packages/$package/Sources/$package/Loom/qr.studio.loom"
        git -C "$repo" diff --check -- "$file"
        git -C "$repo" diff -- "$file" > "$proof/summary/$name.patch"
        test -s "$proof/summary/$name.patch"
        if ! "$tool" "$src" "$RUNNER_TEMP/page-$name" "$RUNNER_TEMP/cache-$name" "$catalog" > "$proof/summary/$name.log" 2>&1; then
            tail -40 "$proof/summary/$name.log" | cut -c1-260
            rc=1
            continue
        fi
        compiled="$RUNNER_TEMP/page-$name/qr.studio.loomb"
        test -s "$compiled"
        if cmp -s "$compiled" "$dest"; then
            echo "Unchanged page for $name"
            rc=1
            continue
        fi
        cp "$compiled" "$dest"
        cp "$src/qr.studio.loom" "$(dirname "$dest")/qr.studio.loom"
        cmp "$compiled" "$dest"
        sha256sum "$compiled" "$src/qr.studio.loom" >> "$proof/summary/$side-pages.sha256"
        envdir="$RUNNER_TEMP/empty-$name"
        mkdir -m700 -p "$envdir"
        driver=LiveCases.py
        timeout 550 sudo unshare --net --setgid "$(id -g)" --setuid "$(id -u)" -- env -i \
            HOME="$envdir" XDG_RUNTIME_DIR="$envdir" XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8 \
            PATH="/usr/bin:/bin" /usr/bin/python3 -Bu "$PWD/checks/$driver" \
            "$PWD/$repo" "$base/Telegram" "$RUNNER_TEMP/runs-$name" "day-$mode" "night-$mode" || rc=1
        for look in day night; do
            mkdir -p "$proof/$mode/$look"
            if [[ -d "$RUNNER_TEMP/runs-$name/$look-$mode" ]]; then
                mv "$RUNNER_TEMP/runs-$name/$look-$mode" "$proof/$mode/$look/$side"
            else
                echo "Missing folder $name $look"
                rc=1
            fi
        done
        df -h .
    done
    (cd "$base"; sha256sum -c "$proof/summary/$side.sha256")
done
/usr/bin/python3 -Bu checks/LiveRead.py "$proof" || rc=1
find "$proof" -name '*.raw' -delete
exit "$rc"
