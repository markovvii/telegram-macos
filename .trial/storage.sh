set -euo pipefail
filter=(--filter 'AIAssistant(EncryptedStorage|AgentMessage|Composer)Tests')
file=.trial/logs/Storage.log
if [[ "$#" == 1 ]]; then filter=();file=.trial/logs/LocalAgent.log; fi
code=0
swift test --build-system native --package-path tools/agent-harness/Packages/LocalAgent --scratch-path /tmp/agent-tests "${filter[@]}" >"$file" 2>&1 || code=$?
grep -aE 'error:|Fatal|Test Case .* (failed|skipped)|Build complete!|Executed [0-9]+ tests' "$file" | tail -32 | cut -c1-300 || true
grep -aE 'Test Case .* (failed|skipped)' "$file" | head -40 || true
tail -10 "$file"
if [[ $VERSION == candidate ]]; then
  grep -aE 'Test Case .*testFirstWriteThroughAnAliasResolvesBothNewAndExistingProfiles.* passed' "$file"
fi
if [[ $code != 0 ]]; then exit "$code"; fi
for t in testAHistorySavedBeforeAgentsCouldWriteStillLoads testAccountKeysAreIsolatedAndAProfileMoveKeepsAccess; do
  grep -aE "Test Case .*$t.* passed" "$file"
done
