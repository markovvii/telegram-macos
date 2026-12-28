#!/bin/bash
set -euo pipefail
test "$GITHUB_REPOSITORY" = markovvii/telegram-macos
test "$(uname -m)" = x86_64
test "${LOOM_PORTABLE:-0}" != 1
test "$(git rev-parse HEAD)" = "$SOURCE"
git apply --check ../checks/fix.patch
git apply ../checks/fix.patch
git diff --check
git diff --stat
out="$RUNNER_TEMP/reports"
mkdir -p "$out"
for tool in /Applications/Xcode_26.4.1.app /Applications/Xcode_26.4.app /Applications/Xcode_26.3.app /Applications/Xcode_26.2.app; do
  if test -d "$tool"; then sudo xcode-select --switch "$tool"; break; fi
done
xcodebuild -version | tee "$out/toolchain.txt"
grep -q '^Xcode 26[.]' "$out/toolchain.txt"
rustup default stable
{ uname -m; swift --version; rustc --version; df -h .; } | tee -a "$out/toolchain.txt"
for pkg in cmake nasm yasm; do
  if ! command -v "$pkg" >/dev/null; then brew install --quiet --force-bottle "$pkg"; fi
done

git -c url.https://github.com/.insteadOf=git@github.com: submodule update --init --depth 1 -- packages/Loom
test "$(git -C packages/Loom rev-parse HEAD)" = af3bd481c37cbe598feece9143d63f98a56c7a41
# The public loom-macos-pin supplies the SwiftPM sources used by SharedCore.
ios=submodules/telegram-ios
git clone -q --single-branch --branch loom-macos-pin --no-checkout --filter=blob:none \
  https://github.com/TelegramMessenger/Telegram-iOS.git "$ios"
git -C "$ios" sparse-checkout set --cone build-system/{lean,SwiftTL} third-party/{lean-runtime,mozjpeg} \
  submodules/{Crc32,CryptoUtils,Emoji,EncryptionProvider,ManagedFile,MediaPreuploadRegistry,MTProtoRustEngine/Primitives} \
  submodules/{MurMurHash32,NetworkLogging,OpenSSLEncryptionProvider,PasscodeCore,Postbox,Reachability,SimBindRules,sqlcipher} \
  submodules/{SSignalKit,StringTransliteration,TelegramApi,TelegramCore,Utils/DarwinDirStat,Utils/RangeSet,WebProxyTransport}
git -C "$ios" checkout -q --detach "$IOS"
test "$(git -C "$ios" rev-parse HEAD)" = "$IOS"
git submodule status packages/Loom "$ios" | tee -a "$out/toolchain.txt"
python3 -B scripts/prepare-telegram-api.py

# The repository's flatc 24.12.23 is arm64 only. Use its Intel release with the same generator.
stage="$RUNNER_TEMP/flat-serialization"
mkdir -p "$stage/scripts"
ln -s "$PWD/submodules" "$stage/submodules"
cp scripts/prepare-flat-serialization.py "$stage/scripts/"
(
  cd "$stage/scripts"
  curl -fsSL --retry 3 --connect-timeout 30 -o flatc.zip \
    https://github.com/google/flatbuffers/releases/download/v24.12.23/MacIntel.flatc.binary.zip
  echo '65dd29a4e69388128d31211dc9f46c43c6ccbb96d959f8e08c85f19cafa1a104  flatc.zip' | shasum -a 256 -c -
  unzip -q flatc.zip flatc
  chmod +x flatc
  ./flatc --version | tee -a "$out/toolchain.txt" | grep -Fx 'flatc version 24.12.23'
  python3 -B prepare-flat-serialization.py
)
python3 -B scripts/prepare-lean-sync-core.py

# Only the three projects linked by packages/SharedCore/Package.swift.
# Use the same schemes, configuration and header layout as configure_frameworks.sh.
source scripts/framework-inputs.sh
for lib in OpenSSL mozjpeg libwebp; do
  case "$lib" in
    OpenSSL) scheme=OpenSSLEncryption ;;
    mozjpeg) scheme=Mozjpeg ;;
    libwebp) scheme=libwebp ;;
  esac
  project=$(framework_project_dir "$PWD" "$lib")
  echo "Building $scheme"
  if ! xcrun xcodebuild build -skipPackagePluginValidation -jobs 3 \
    -project "$project/$scheme.xcodeproj" -scheme "$scheme" -configuration Release \
    ARCHS=x86_64 ONLY_ACTIVE_ARCH=NO BUILD_LIBRARY_FOR_DISTRIBUTION=YES -destination 'generic/platform=macOS' \
    -derivedDataPath "$RUNNER_TEMP/native/$lib" > "$RUNNER_TEMP/$lib.log" 2>&1; then
    tail -60 "$RUNNER_TEMP/$lib.log" | cut -c1-350 | tee "$out/$lib.txt"
    exit 1
  fi
  framework_outputs_present "$PWD" "$lib" || { echo "Incomplete $lib build"; exit 1; }
done
provider="$ios/submodules/OpenSSLEncryptionProvider/SharedHeaders"
sh scripts/sync-headers.sh core-xprojects/openssl/build/openssl/include "$provider/openssl/include"
sh scripts/sync-headers.sh "$ios/submodules/EncryptionProvider/PublicHeaders" "$provider/EncryptionProvider"
sh scripts/sync-headers.sh core-xprojects/libwebp/build/libwebp/include submodules/libwebp/SharedHeaders/libwebp/include

# tgtest prepares the app Rust bridge, builds the tests and runs the selected XCTest class.
df -h .
export TMPDIR="$RUNNER_TEMP/swift-tmp"
mkdir -p "$TMPDIR"
status=0
python3 -Bu tools/tgtest --serial --package packages/InputDataUI LoomKeyRecordingTests 2>&1 | tee "$out/tgtest.txt" || status=$?
for log in "$TMPDIR"/tgtest-*/packages-InputDataUI-build.log; do
  if test -f "$log"; then
    { grep -E 'error:|failed:|Undefined symbols' "$log" | cut -c1-350 | head -40 || true
      tail -18 "$log" | cut -c1-350; } > "$out/build.txt"
  fi
done
if test "$status" -ne 0 && test -f "$out/build.txt"; then cat "$out/build.txt"; fi
for log in "$TMPDIR"/tgtest-*/packages-InputDataUI.log; do
  if test -f "$log"; then
    cp "$log" "$out/xctest.txt"
    grep -E 'LoomKeyRecordingTests|Executed [0-9]+ tests|error:' "$log" | tail -24 || true
  fi
done
test "$status" = 0 || exit "$status"
grep -E 'Test Case .*LoomKeyRecordingTests.*testKeysStayWithTheirWindowTheFieldWithTheCaretAndACoveringModal.*passed' "$out/xctest.txt"
