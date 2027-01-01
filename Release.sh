set -eu -o pipefail
mode=$1
log="$RUNNER_TEMP/logs/$mode.txt"
df -h .
if ! python3 -Bu packages/TelegramHost/build.py --engine "$RUNNER_TEMP/engine" --configuration release --sample-account --jobs 3 > "$log" 2>&1; then
  grep -a -E 'error:|Error:|^Missing|not found|doesn.t exist' "$log" | cut -c1-256 | head -42 || true
  tail -28 "$log" | cut -c1-293
  exit 1
fi
tail -6 "$log" | cut -c1-220
d=$(realpath packages/TelegramHost/.build/release)
test -x "$d/Telegram"
out="$RUNNER_TEMP/$mode"
mkdir -p "$out"
python3 -B - "$d" "$out" <<'PY'
from pathlib import Path
import os,sys,shutil,subprocess
src,out=map(Path,sys.argv[1:])
def add(p):
 target=out/p.name
 if target.exists():return
 if p.is_file():shutil.copy2(p,target)
 elif p.is_dir():shutil.copytree(p,target)
for p in src.iterdir():
 if p.name.startswith('.') or p.name.endswith(('.build','.d','.json.tmp','.o','.swiftmodule','.swiftdoc','.swiftsourceinfo','.swiftdeps','.a','.pcm','.yaml','.priors')):continue
 if p.is_dir() and p.name in ['Modules','ModuleCache','index','DerivedSources','description','Headers']:continue
 if p.is_dir() and p.name.endswith(('.product','.derived','.tool','.dSYM')):continue
 add(p)
for p in list(out.iterdir()):
 if not p.is_file() or not os.access(p,os.X_OK):continue
 with p.open('rb') as f:
  if f.read(4)!=b'\x7fELF':continue
 lib=subprocess.run(['ldd',str(src/p.name)],capture_output=True,text=True).stdout
 for line in lib.splitlines():
  if ' => ' not in line:continue
  name=line.split(' => ')[1].split(' (')[0].strip()
  if not name.startswith(('/home/runner/','/tmp/','/opt/','/usr/share/swift','/usr/local/swift')):continue
  if Path(name).is_file():add(Path(name))
print('Bundle entries',len(list(out.iterdir())))
PY
for path in packages/Loom/Devkit/gpui/target/release/libloom_gpui.so core-xprojects/calls/build/x64/lib/*.so*; do
  if test -f "$path"; then cp -L "$path" "$out/"; fi
done
export LD_LIBRARY_PATH="$out:${LD_LIBRARY_PATH:-}"
ldd "$out/Telegram" > "$RUNNER_TEMP/logs/libs-$mode.txt"
if grep 'not found' "$RUNNER_TEMP/logs/libs-$mode.txt"; then exit 1; fi
du -sh "$out"
sha256sum "$out/Telegram"
tar -C "$out" -cf - . | zstd -2 -T2 > "$RUNNER_TEMP/$mode.tar.zst"
df -h .
