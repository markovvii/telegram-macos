#!/bin/bash
set -euo pipefail
test "$GITHUB_REPOSITORY" = markovvii/telegram-macos
test "$(uname -m)" = arm64
test "$(git rev-parse HEAD)" = "$SOURCE"
git apply --check ../checks/visible.patch
url=packages/FoundationUtils/Sources/FoundationUtils/FileDownload.swift
mkdir -p "$RUNNER_TEMP/reports"
xcrun swiftc -typecheck -target x86_64-apple-macosx10.13 "$url" > "$RUNNER_TEMP/unchanged-intel.log" 2>&1 || { grep -E "only available|error:" "$RUNNER_TEMP/unchanged-intel.log" |head -12 || true; }
xcrun swiftc -typecheck -target arm64-apple-macosx11.0 "$url"
git apply ../checks/visible.patch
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
for generator in telegram-api flat-serialization lean-sync-core; do
  echo "Preparing $generator"
  python3 -B "scripts/prepare-$generator.py"
done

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
    BUILD_LIBRARY_FOR_DISTRIBUTION=YES -destination 'generic/platform=macOS' \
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

# Supplementary ARM64 tests. Report the package deployment-target failure above separately.
# Run the same bridge setup as tools/tgtest, using the Swift compiler's ARM64 macOS 11 target for this test build.
df -h .
export TMPDIR="$RUNNER_TEMP/swift-tmp"
mkdir -p "$TMPDIR"
test ! -e "$out/xctest.txt"
bash rust/app/build.sh > "$RUNNER_TEMP/rust-build.log" 2>&1 || { tail -35 "$RUNNER_TEMP/rust-build.log"; exit 1; }
args=(--package-path packages/InputDataUI --jobs 3 -Xswiftc -target -Xswiftc arm64-apple-macosx11.0)
status=0
swift build --build-tests "${args[@]}" > "$RUNNER_TEMP/swiftbuild.log" 2>&1 || status=$?
{ grep -E 'error:|failed:|Undefined symbols' "$RUNNER_TEMP/swiftbuild.log" | cut -c1-350 | head -40 || true
  tail -18 "$RUNNER_TEMP/swiftbuild.log" | cut -c1-350; } > "$out/build.txt"
cat "$out/build.txt"
test "$status" = 0 || exit "$status"
status=0
swift test --skip-build "${args[@]}" > "$out/xctest.txt" 2>&1 || status=$?
grep -E 'LoomKeyRecordingTests|Executed [0-9]+ tests|error:' "$out/xctest.txt" | tail -24 || true
grep -E 'Test Case .*LoomKeyRecordingTests.*testKeysStayWithTheirWindowTheFieldWithTheCaretAndACoveringModal.*passed' "$out/xctest.txt"
exit "$status"
