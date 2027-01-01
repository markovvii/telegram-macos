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
    ;;
*) exit 2 ;;
esac
