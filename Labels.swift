        if let run = ProcessInfo.processInfo.environment["ROW_MEASUREMENT"] {
            if let path = try? FileManager.default.destinationOfSymbolicLink(atPath: "/proc/self/exe") { print("EXECUTED-BINARY \(path)") }
            let text = "See more below"
            let link = TextEntitiesMessageAttribute(entities: [.init(range: 4 ..< 8, type: .TextUrl(url: "https://example.org/"))])
            let linked = makeChatTestMessage(stableId: 71, id: MessageId(peerId: chat.groupId, namespace: cloud, id: 71), timestamp: 1_800_000_000, flags: [.Incoming], author: chat.friend, text: text, attributes: [link], peers: chat.peers)
            let native = ChatLoomDrawnRowNative()
            let samples: [(String, Message)] = [
                ("plain", message(cloud, incoming: true)),
                ("link", linked),
                ("voice", message(cloud, incoming: true, voice)),
                ("poll", message(cloud, incoming: true, poll)),
                ("sticker", message(cloud, incoming: true, sticker))
            ]
            for (name, sample) in samples {
                let item = ChatLoomHistoryItems.message(CGSize(width: 460, height: 0), entry: bubbleTestEntry(sample, isRead: false), interaction: chat.interaction, presentation: theme)
                _ = item.makeSize(460, oldWidth: 0)
                let row = try XCTUnwrap(item as? ChatHistoryMessageRow)
                @inline(never) func build() -> Int {
                    let label = row.accessibilityLabel
                    let actions = (item.accessibilityCustomActions ?? []) + native.linkActions(row)
                    return actions.reduce(actions.count + (label?.utf8.count ?? 0)) { $0 + $1.name.utf8.count }
                }
                let unit = build()
                let loops = 4000
                var check = 0
                for pass in 0 ..< 12 {
                    let start = DispatchTime.now().uptimeNanoseconds
                    for _ in 0 ..< loops { check &+= build() }
                    let nanos = DispatchTime.now().uptimeNanoseconds - start
                    print("ROW-ACTIONS \(run) \(name) \(pass) \(nanos) \(loops) \(unit)")
                }
                XCTAssertEqual(check, unit * loops * 12)
            }
            return
        }
