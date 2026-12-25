#!/bin/bash
set -euo pipefail
case "$1" in
  base|assistant) revision=$1 ;;
  *) exit 2 ;;
esac
test -f "$TELEGRAM_ENGINE/Package.swift"
test -s "$CLIENT_CALLS_LIBRARY/libcall_engine.so"
log=.trial/logs/AppWiring.log
code=0
swift test --build-system native --package-path packages/AppWiring --scratch-path /tmp/telegram-tests >"$log" 2>&1 || code=$?
echo "AppWiring $revision: swift test exit $code"
grep -aE 'Build complete!|Test Case .* (failed|skipped)|Executed [0-9]+ tests' "$log" | tail -35 || true
cases=(testSceneEffectsHooksAreInstalled testThePhotoEditorIsConnectedAndHasItsStickers testTheTimerForExistingChatsAsksWhichOnes testEveryAppInstallsThePagesOfTheSettings)
if [[ "$revision" = assistant ]]; then
  cases+=(testTheAssistantReachesAnAccount testTheAssistantKnowsTheSettingsOfTheApp testTheChatListShowsTheAssistant testTheAssistantAnswersOnceWithTheCodeOfALink)
fi
missing=0
for name in "${cases[@]}"; do
  grep -aE "Test Case .*$name.* passed" "$log" || { echo "Passing case not found: $name"; missing=1; }
done
grep -aE 'Test Case .* (failed|skipped)' "$log" >.trial/logs/failed-or-skipped.txt || true
if [[ "$code" != 0 ]]; then
  grep -aE ':[0-9]+(:[0-9]+)?: error:|^error:|Fatal|undefined reference|Test Case .* failed' "$log" | cut -c1-400 | sort -u | head -80 || true
  grep -aE -m 1 -B 4 -A 30 'Fatal error:|Thread [0-9]+.*crashed:|Assertion failed:' "$log" || true
  tail -15 "$log"
  exit "$code"
fi
grep -aE 'Executed [1-9][0-9]* tests, with 0 failures' "$log" | tail -1
exit "$missing"
