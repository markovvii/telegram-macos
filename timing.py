from pathlib import Path
src=Path('packages/FeatureScreensUI/Sources/FeatureScreensUI/ShareUI/ShareRecipients.swift')
data=src.read_text()
needle='        let localPeers = engine.contacts.searchTypedPeers(query) |> map { $0.map(Self.renderedPeer) }\n'
assert data.count(needle) == 1
src.write_text(data.replace(needle, '''        let found = engine.contacts.searchTypedPeers(query) |> map { $0.map(Self.renderedPeer) }
        let localPeers = ProcessInfo.processInfo.environment["TG_QA_SLOW_RECIPIENTS"] == "1" ? (found |> delay(3.0, queue: .mainQueue())) : found
'''))
