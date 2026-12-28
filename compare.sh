#!/bin/bash
set -euo pipefail
out="$RUNNER_TEMP/proof"
mkdir -p "$out/case"
cd "$out/case"
cat > parts.loom <<'END'
state parts = nil
state received = nil

on readDate(seconds, zone) {
    parts = zone == nil ? dateParts(seconds) : dateParts(seconds, zone)
}

on receive(value) {
    received = value
}

Text(text: str(received))
END
cat > parts.test.loom <<'END'
test "control - a UTC date computed by the document" {
    handle("readDate", args: [1767222000, "UTC"])
    expect(state("parts").tzOffset == 0)
    handle("receive", args: [state("parts").year])
    expect(state("received") == 2025)
}

test "control - the same instant in Kathmandu in the document" {
    handle("readDate", args: [1767222000, "Asia/Kathmandu"])
    expect(state("parts").year == 2026)
    expect(state("parts").minute == 45)
    handle("receive", args: [state("parts").tzOffset])
    expect(state("received") == 20700)
}

test "argument - the same UTC year computed by the test" {
    handle("receive", args: [dateParts(1767222000, "UTC").year])
    expect(state("received") == 2025)
}

test "argument - the same Kathmandu offset computed by the test" {
    handle("receive", args: [dateParts(1767222000, "Asia/Kathmandu").tzOffset])
    expect(state("received") == 20700)
}

test "argument - subtract the local offset before dispatch" {
    handle("readDate", args: [1767222000, nil])
    expect(state("parts").tzOffset != nil)
    handle("receive", args: [1767222000 - dateParts(1767222000).tzOffset])
    expect(state("received") == 1767222000 - state("parts").tzOffset)
}

test "expect - read a year without calling a handler" {
    expect(dateParts(1767222000, "Asia/Kathmandu").year == 2026)
}
END
export LOOM_DEVELOPER_CLI=1 LOOM_CLI_NO_BUILD=1
for source in swift rust;do
  bin="$RUNNER_TEMP/$source"
  test -x "$bin/loomc-telegram"
  test -s "$bin/libloom_bridge.dylib"
  otool -L "$bin/loomc-telegram" | tee "$out/tool-$source.txt"
  shasum -a 256 "$bin/loomc-telegram" "$bin/libloom_bridge.dylib"
  for zone in UTC Asia/Kathmandu; do
    key="$source-${zone##*/}"
    status=0
    TZ="$zone" LOOM_TIMEZONE="$zone" DYLD_LIBRARY_PATH="$bin" DYLD_FALLBACK_LIBRARY_PATH="$bin:/usr/lib" "$bin/loomc-telegram" test "$PWD/parts.loom" --json > "$out/$key.json" 2> "$out/$key.err" || status=$?
    echo "$key exited $status"
    tail -8 "$out/$key.err" |cut -c1-245
    head -c120 "$out/$key.json"
    echo
  done
done
python3 -B - "$out" <<'PY'
import sys,json
from pathlib import Path
out=Path(sys.argv[1])
failed=False
for zone in ["UTC","Kathmandu"]:
    for source in ["swift","rust"]:
        result=json.loads((out/(source+"-"+zone+".json")).read_text())
        misses=[(case["name"],case["error"]) for case in result["tests"] if case.get("error")]
        print(zone,source,result["passed"],"passed,",result["failed"],"failed",misses)
        if (len(result["tests"])!=6 or any(name.startswith("control") for name,why in misses)
            or len(misses)!=result["failed"] or (source=="swift" and misses)): failed=True
        if source=="rust" and not misses: print("No regression observed in the Rust compiler for",zone)
assert not failed
PY
