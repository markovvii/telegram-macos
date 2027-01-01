#!/usr/bin/env bash
set -euo pipefail

root="$GITHUB_WORKSPACE"
cd "$root/app"
logs="$root/logs"
mkdir -p "$logs"
export LANG=C.UTF-8
case "$1" in
linux)
    test "$GITHUB_REPOSITORY" = markovvii/telegram-macos
    test "$(git rev-parse HEAD)" = "$SOURCE"
    test "$(git rev-parse HEAD:packages/Loom)" = "$LOOM"
    git diff --exit-code HEAD
    echo "$SOURCE" > "$logs/revision"
    echo "$LOOM" > "$logs/loom"
    deps=(libcurl4-openssl-dev libssl-dev libzstd-dev libicu-dev libxml2-dev xvfb xauth zstd fonts-dejavu-core libfontconfig-dev libfreetype-dev pkg-config clang-18 lld-18 lld llvm-18 libasound2-dev)
    if [[ "$KIND" != fast ]]; then
        deps+=(libvulkan1 libgl1-mesa-dri libxcb-present0 libxfixes3 libxcb-shape0 libxcb-xkb1 libwebkit2gtk-4.1-dev xdotool
          gsettings-desktop-schemas imagemagick openbox dbus-x11 dbus-daemon at-spi2-core gir1.2-atspi-2.0 python3-gi
          mesa-vulkan-drivers nasm libwayland-dev libx11-xcb-dev libxcb-randr0-dev libxcb-xfixes0-dev libxkbcommon-dev
          libxkbcommon-x11-dev libxcb1-dev cmake ninja-build meson gperf libpulse-dev libpipewire-0.3-dev libglib2.0-dev
          libgbm-dev libdrm-dev libegl-dev libgl-dev zlib1g-dev libx11-dev libxcomposite-dev libxdamage-dev libxext-dev
          libxfixes-dev libxrandr-dev libxtst-dev ffmpeg procps util-linux python3-xlib x11-xserver-utils python3-pil python3-psutil x11-utils)
    fi
    sudo apt-get -o Acquire::Retries=3 -q update
    sudo apt-get -o Acquire::Retries=3 -q install -y --no-install-recommends "${deps[@]}"
    rustup default stable
    if swift --version | grep -Eq 'Swift version 6\.[4-9]'; then echo 'SYSTEM_SWIFT=yes' >> "$GITHUB_ENV"; fi
    ;;
pin)
    git config --global url.https://github.com/.insteadOf git@github.com:
    git config --global http.version HTTP/1.1
    { swift --version; rustc --version; cargo --version; } | tee "$logs/toolchain"
    git submodule update --init --depth 1 -- packages/Loom
    test "$(git -C packages/Loom rev-parse HEAD)" = "$LOOM"
    git -C packages/Loom diff --exit-code HEAD
    if [[ "$KIND" == fast || "$KIND" == pages ]]; then exit 0; fi
    git config submodule.submodules/tg_owt.url https://github.com/macosswift/tg_owt.git
    git config submodule.submodules/tgcalls.url https://github.com/TelegramMessenger/tgcalls.git
    git submodule update --init --depth 1 --jobs 3 -- third-party/widget-sandbox third-party/twidget submodules/tlottie submodules/tinyasr submodules/libprisma submodules/tg_owt submodules/tgcalls
    git -C submodules/tg_owt submodule update --init --recursive --depth 1 --jobs 3
    git clone -q --single-branch --branch loom-macos-pin --no-checkout --filter=blob:none https://github.com/TelegramMessenger/Telegram-iOS.git submodules/telegram-ios
    git -C submodules/telegram-ios checkout -q --detach "$IOS"
    git -C submodules/telegram-ios submodule update --init --jobs 2 -- third-party/mtproto-engine third-party/td/td
    test "$(git -C submodules/telegram-ios rev-parse HEAD)" = "$IOS"
    git -C submodules/telegram-ios diff --exit-code HEAD
    git diff --exit-code --ignore-submodules=all HEAD
    {
        git ls-tree HEAD -- core-xprojects submodules third-party rust packages/Loom packages/TelegramHost packages/PlatformServices packages/WalletEngine tools/engine packages/ChatExportUI/Sources/ChatExport/Templates
        echo "public ios $IOS"
        cat "$logs/toolchain"
    } | tee "$logs/native-inputs"
    python3 -Bu tools/engine/stage.py --jobs 4 "$RUNNER_TEMP/engine" > "$logs/stage.log" 2>&1 || { tail -60 "$logs/stage.log"; exit 1; }
    df -h .
    ;;
build)
    mkdir -p "$root/native"
    cp "$logs/native-inputs" "$root/native/inputs"
    python3 -Bu core-xprojects/calls/calls.py core-xprojects/calls/build --arch x64 --jobs 2 > "$logs/calls.log" 2>&1 &
    calls=$!
    (
        cd packages/TelegramHost
        python3 -Bu - <<'PY'
import os
from pathlib import Path
import shutil
import build
folder = Path(os.environ["GITHUB_WORKSPACE"]) / "native"
engine = Path(os.environ["RUNNER_TEMP"]) / "engine"
for source, name in [(build.engine_library(engine, 2), "libclient_native.a"), (build.window_library(2), "libloom_gpui.so")]:
    shutil.copy2(source / name if source.is_dir() else source, folder / name)
PY
    ) > "$logs/libraries.log" 2>&1 || { tail -80 "$logs/libraries.log"; exit 1; }
    CARGO_BUILD_JOBS=2 bash rust/app/build.sh > "$logs/bridge.log" 2>&1 || { tail -60 "$logs/bridge.log"; exit 1; }
    wait "$calls" || { tail -60 "$logs/calls.log"; exit 1; }
    calls_dir=core-xprojects/calls/build/x64
    test -s "$calls_dir/lib/libcall_engine.so"
    test -s rust/app/build/libloom_bridge.a
    (cd "$calls_dir/lib" && sha256sum -c ../SHA256SUMS)
    (cd "$root/native" && sha256sum libclient_native.a libloom_gpui.so ../app/rust/app/build/libloom_bridge.a > SHA256SUMS)
    cd "$root"
    tar -chf - native app/rust/app/build/libloom_bridge.a "app/$calls_dir/lib" "app/$calls_dir/include" "app/$calls_dir/SHA256SUMS" | zstd -T0 -3 -o native.tar.zst
    du -h native.tar.zst
    ;;
restore)
    cd "$root"
    zstd -dc native.tar.zst | tar -xf -
    python3 -Bu checks/NativeProof.py native/inputs "$logs/native-inputs"
    (cd native && sha256sum -c SHA256SUMS)
    (cd app/core-xprojects/calls/build/x64/lib && sha256sum -c ../SHA256SUMS)
    df -h .
    ;;
*) exit 2 ;;
esac
