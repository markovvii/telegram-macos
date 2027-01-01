#!/usr/bin/env bash
# Run only on an isolated GitHub Actions runner. Every launch gets fresh Xvfb, session bus and synthetic profile.
set -euo pipefail
test "$GITHUB_ACTIONS" = true
test "$GITHUB_REPOSITORY" = markovvii/telegram-macos
test "$GITHUB_ACTOR" = markovvii
cd "$GITHUB_WORKSPACE"
proof="$RUNNER_TEMP/proof"
test -s "$proof/summary/origin.json"
tool=$(cat "$RUNNER_TEMP/loom-screens-path")
test -x "$tool"
read -ra modes <<< "$QR_MODES"
test "${#modes[@]}" -gt 0
rc=0
for side in before after; do
    if [[ "$side" == before ]]; then repo=app; package=QrStudioUI; else repo=candidate; package=SettingsUI; fi
    base="$RUNNER_TEMP/$side"
    file="packages/$package/Sources/$package/Loom/qr.studio.loom"
    git -C "$repo" diff --exit-code HEAD -- "$file" packages/LoomTelegram/Sources
    catalog="$GITHUB_WORKSPACE/$repo/packages/LoomTelegram/Sources/LoomTelegram/Resources/TelegramLibraries.json"
    mapfile -t matches < <(cd "$base"; find . -type f -path "*/Loom/qr.studio.loomb")
    test "${#matches[@]}" = 1
    relative="${matches[0]}"
    test -s "$base/$relative"
    (cd "$base"; sha256sum Telegram libloom_gpui.so "$relative") > "$proof/summary/$side.sha256"
    # Keep the pristine bundle (including OfficialPages) for stock and integrity rechecks.
    # In the isolated launch directory only, unlink the compiled document before placing a fixture.
    sandbox="$RUNNER_TEMP/launch-$side"
    cp -al "$base" "$sandbox"
    if [[ -d "$sandbox/OfficialPages" ]]; then mv "$sandbox/OfficialPages" "$RUNNER_TEMP/$side-cache"; fi
    for mode in "${modes[@]}"; do
        if [[ "$mode" == shareReady && "$side" == after ]]; then continue; fi
        label="$side-$mode"
        echo "------------ $label"
        python3 -B checks/ExactPage.py "$side" "$mode"
        runbase="$base"
        if [[ "$mode" != stock ]]; then
            runbase="$sandbox"
            src="$RUNNER_TEMP/fixture-$label"
            target="$RUNNER_TEMP/page-$label"
            if ! "$tool" "$src" "$target" "$RUNNER_TEMP/compiler-$side" "$catalog" > "$proof/summary/$label.log" 2>&1; then
                tail -25 "$proof/summary/$label.log" | cut -c1-260
                rc=1
                continue
            fi
            compiled="$target/qr.studio.loomb"
            test -s "$compiled"
            if cmp -s "$compiled" "$base/$relative"; then echo "Missing fixture in $label"; rc=1; continue; fi
            unlink "$sandbox/$relative"
            cp "$compiled" "$sandbox/$relative"
            cmp "$compiled" "$sandbox/$relative"
            (cd "$sandbox"; sha256sum Telegram libloom_gpui.so "$relative") > "$proof/summary/$label.sha256"
            cmp "$base/Telegram" "$sandbox/Telegram"
            cmp "$base/libloom_gpui.so" "$sandbox/libloom_gpui.so"
        fi
        envdir="$RUNNER_TEMP/private-$label"
        mkdir -m700 "$envdir"
        timeout 420 sudo unshare --net --setgid "$(id -g)" --setuid "$(id -u)" -- env -i \
            HOME="$envdir" XDG_RUNTIME_DIR="$envdir" XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8 \
            PATH="/usr/bin:/bin" /usr/bin/python3 -Bu "$PWD/checks/ExactCases.py" \
            "$PWD/$repo" "$runbase/Telegram" "$RUNNER_TEMP/runs-$label" "day-$label" "night-$label" || rc=1
        for look in day night; do
            mkdir -p "$proof/$mode/$look"
            if [[ -d "$RUNNER_TEMP/runs-$label/$look-$label" ]]; then
                mv "$RUNNER_TEMP/runs-$label/$look-$label" "$proof/$mode/$look/$side"
            else
                echo "Missing result folder $label $look"
                rc=1
            fi
        done
        (cd "$base"; sha256sum -c "$proof/summary/$side.sha256")
    done
    git -C "$repo" diff --exit-code HEAD -- "$file" packages/LoomTelegram/Sources
    df -h .
done
/usr/bin/python3 -Bu checks/ExactRead.py "$proof" "${modes[@]}" || rc=1
exit "$rc"
