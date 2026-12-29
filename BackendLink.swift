let text = "See " + menuTitle + " here"
        let link = TextEntitiesMessageAttribute(entities: [.init(range: 4 ..< (4 + menuTitle.utf16.count), type: .TextUrl(url: "https://example.org/"))])
        let source = makeChatTestMessage(stableId: 71, id: EngineMessage.Id(peerId: chat.groupId, namespace: cloud, id: 71), timestamp: 1_800_000_000, flags: [.Incoming], author: chat.friend, text: text, attributes: [link], peers: chat.peers)
        let native = ChatLoomDrawnRowNative()
        for hiddenLink in [false, true] {
            let item = hiddenLink ? source.withUpdatedAttributes([TextEntitiesMessageAttribute(entities: [.init(range: 4 ..< (4 + menuTitle.utf16.count), type: .Spoiler), .init(range: 4 ..< (4 + menuTitle.utf16.count), type: .TextUrl(url: "https://example.org/"))])]) : source
            let row = try XCTUnwrap(ChatLoomHistoryItems.message(CGSize(width: 460, height: 0), entry: bubbleTestEntry(item, isRead: false), interaction: chat.interaction, presentation: theme) as? ChatCompactTextItem)
            _ = row.makeSize(460)
            let titles = native.linkActions(row, label: row.accessibilityLabel).map(\.name)
            print("LINK-CHECK hidden=\(hiddenLink) link titles=\(titles) actions=\(row.accessibilityCustomActions?.map(\.name) ?? [])")
            XCTAssertEqual(titles, hiddenLink ? [] : ["\(native.qaOpenTitle) — \(menuTitle)"])
            XCTAssertEqual(row.accessibilityCustomActions?.filter { $0.name == menuTitle }.count, 1)
            XCTAssertNil(row.accessibilityHelp)
        }
