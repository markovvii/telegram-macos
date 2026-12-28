from pathlib import Path
src=Path('packages/TelegramCoreBackend/Sources/TelegramEngineBackend/LoomAppDataAccountBackend.swift')
data=src.read_text()
needle='            let local = engine.contacts.searchTypedPeers(query)\n'
assert data.count(needle)==1
src.write_text(data.replace(needle, '''            let found = engine.contacts.searchTypedPeers(query)
            let local = ProcessInfo.processInfo.environment["TG_QA_SLOW_DISCOVERY"] == "1" ? (found |> delay(3.0, queue: .mainQueue())) : found
'''))
