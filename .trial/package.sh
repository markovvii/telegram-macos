#!/bin/bash
set -euo pipefail
package=$1
case "$package" in
  AIAssistantUI) cases=(testFramerDecodesAStreamSplitAtEveryOffset testStationaryWindowRetainsHighlightAndArmTiming testBuiltInHTMLMatchesPersistedWidgetSignatures) ;;
  AppWiring) cases=(testSceneEffectsHooksAreInstalled testThePhotoEditorIsConnectedAndHasItsStickers testTheAssistantAnswersOnceWithTheCodeOfALink) ;;
  *) exit 2 ;;
esac
test -n "$TELEGRAM_ENGINE"
test -f "$TELEGRAM_ENGINE/Package.swift"
test -s "$CLIENT_CALLS_LIBRARY/libcall_engine.so"
log=.trial/logs/$package.log
code=0
swift test --build-system native --package-path "packages/$package" --scratch-path /tmp/telegram-tests >"$log" 2>&1 || code=$?
echo "$package swift test exit $code"
grep -aE 'Build complete!|Test Case .* (failed|skipped)|Executed [0-9]+ tests' "$log" | tail -15 || true
if [ "$code" -ne 0 ]; then
  grep -aE 'error:|Fatal|undefined reference|Test Case .* failed' "$log" | cut -c1-400 | sort -u | head -80 || true
  grep -aE -m 1 -B 4 -A 30 'Fatal error:|Thread [0-9]+.*crashed:|Assertion failed:' "$log" || true
  grep -aE 'Test Case .* started' "$log" | tail -1 || true
  tail -15 "$log"
  exit "$code"
fi
grep -aE 'Executed [1-9][0-9]* tests, with 0 failures' "$log" | tail -1
for name in "${cases[@]}"; do
  grep -aE "Test Case .*$name.* passed" "$log" || { echo "Passing case not found: $name"; exit 1; }
done
