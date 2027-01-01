#!/usr/bin/env bash
set -euo pipefail
cd "$GITHUB_WORKSPACE/app/packages/SettingsUI"
out="$GITHUB_WORKSPACE/settings-cache"
mkdir -p "$out"
test -d .build
du -sh .build
df -h .
GIB=$((1024 * 1024 * 1024))
free=$(df --output=avail -B1 . | tail -1)
limit=$((3 * GIB))
if (( free < limit + 4 * GIB )); then echo 'Insufficient free space for archiving the Swift cache'; exit 0; fi
# Include products, modules, objects and the SwiftPM build database. Exclude indexes and download caches.
if ! tar --exclude=.build/repositories --exclude=.build/checkouts --exclude='*/index/store' --exclude='*/Index.noindex' --exclude='*/index-build' --exclude='*/index-store' --exclude='*/IndexStore' -cf - .build | zstd -T2 -3 --quiet | head -c "$((limit+1))" > "$out/settings.tar.zst"
then
    echo 'The incremental cache is larger than the limit or could not be archived'
    rm -f "$out/settings.tar.zst"
    exit 0
fi
cd "$out"
if (( $(stat -c %s settings.tar.zst) > limit )); then rm -f settings.tar.zst; exit 0; fi
zstd -qt settings.tar.zst
sha256sum settings.tar.zst > SHA256SUMS
cp ../logs/{revision,toolchain,loom,native-source,native-inputs} .
du -sh .
echo 'available=yes' >> "$GITHUB_OUTPUT"
