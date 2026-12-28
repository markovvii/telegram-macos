set -eu -o pipefail
mode=$1
ref=$2
dest="$RUNNER_TEMP/$mode"
mkdir -p "$dest"
core="packages/Loom"
if [ "$mode" = "rust" ]; then
  git -C "$core" restore --worktree -- Devkit/gpui/src/desktop/stage.rs Devkit/gpui/src/desktop/stage/damage.rs Devkit/gpui/src/desktop/window.rs
  git -C "$core" checkout --detach "$ref"
fi
test "$(git -C "$core" rev-parse HEAD)" = "$ref"
python3 -B ../checks/count.py "$core/Devkit/gpui/src/desktop"
git -C "$core" diff --check
git -C "$core" diff --stat
git -C "$core" diff > "$dest/probes.diff"
log="$RUNNER_TEMP/$mode.txt"
if ! (cd packages/TelegramHost && python3 -B -c 'import build; build.window_library(4)') > "$log" 2>&1; then
  grep -aiE '^error|failed|not found' "$log" |cut -c1-212 |head -13 || true
  tail -51 "$log" |cut -c1-264
  exit 1
fi
tail -6 "$log" |cut -c1-254
cp "$core/Devkit/gpui/target/release/libloom_gpui.so" "$dest/"
cd "$dest"
sha256sum libloom_gpui.so
printf '%s\n' "$ref" > ref.txt
nm -D --defined-only libloom_gpui.so | awk 'NF == 3 {print $3}' |sort > symbols.txt
wc -l symbols.txt
df -h .
