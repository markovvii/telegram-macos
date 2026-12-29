do {
            let buttonName = translate(key: "RichTextEditor.ButtonEditorTitle", []) + " — " + menuTitle
            let keyboard = resizeMarkup(actionTitle: menuTitle, inline: true)
            let plain = chat.message(81, incoming: true, text: "Choose", attributes: [keyboard])
            let photo = chat.message(82, incoming: true, media: [localTestPhoto(9_700_082)], attributes: [keyboard])
            let previousCallback = chat.interaction.requestMessageActionCallback
            let previousVote = chat.interaction.vote
            defer {
                chat.interaction.requestMessageActionCallback = previousCallback
                chat.interaction.vote = previousVote
            }
            var callbacks: [EngineMessage.Id] = []
            chat.interaction.requestMessageActionCallback = { id, _, callback in
                XCTAssertEqual(callback?.data.makeData(), Data([1, 2]))
                callbacks.append(id)
            }
            for sample in [plain, photo] {
                let entry = bubbleTestEntry(sample, isRead: false)
                let row = ChatLoomHistoryItems.message(CGSize(width: 460, height: 0), entry: entry, interaction: chat.interaction, presentation: theme)
                _ = row.makeSize(460, oldWidth: 0)
                let markup = try XCTUnwrap((row as? ChatCompactTextItem)?.markup ?? (row as? ChatCompactMediaItem)?.markup)
                XCTAssertEqual(markup.rows.first?.last?.source.title.string, menuTitle)
                let actions = try XCTUnwrap(row.accessibilityCustomActions)
                XCTAssertEqual(actions.map(\.name), ["Open", buttonName, menuTitle, L.voiceOver.messageContextReply])
                let command = try XCTUnwrap(actions.first { $0.name == menuTitle })
                let button = try XCTUnwrap(actions.first { $0.name == buttonName })
                callbacks.removeAll()
                _ = command.perform()
                XCTAssertTrue(callbacks.isEmpty)
                XCTAssertTrue(button.perform())
                XCTAssertEqual(callbacks, [sample.id])
                print("BUTTON-CHECK row=\(type(of: row)) names=\(actions.map(\.name)) callbacks=\(callbacks.count)")
            }
            let options = [menuTitle, "Green"].enumerated().map { index, text in
                TelegramMediaPollOption(text: text, entities: [], opaqueIdentifier: Data([UInt8(index)]), date: nil, addedBy: nil)
            }
            let question = TelegramMediaPoll(pollId: EngineMedia.Id(namespace: Namespaces.Media.CloudPoll, id: 83), publicity: .anonymous,
                                             kind: .poll(multipleAnswers: false), text: "Choose", textEntities: [], options: options,
                                             correctAnswers: nil, results: poll.results, isClosed: false, deadlineTimeout: nil, deadlineDate: nil, pollHash: 0)
            let ballot = chat.message(83, incoming: true, media: [question])
            let card = try XCTUnwrap(ChatCompactCardItem.make(CGSize(width: 460, height: 0), entry: bubbleTestEntry(ballot), interaction: chat.interaction, presentation: theme))
            _ = card.makeSize(460, oldWidth: 0)
            var votes: [[Data]] = []
            chat.interaction.vote = { id, identifiers, _ in
                XCTAssertEqual(id, ballot.id)
                votes.append(identifiers)
            }
            let choices = try XCTUnwrap(card.accessibilityCustomActions)
            XCTAssertEqual(question.options.first?.text, menuTitle)
            XCTAssertEqual(Array(choices.map(\.name).prefix(2)), [menuTitle, "Green"])
            XCTAssertEqual(choices.filter { $0.name == menuTitle }.count, 1)
            let option = try XCTUnwrap(choices.first { $0.name == menuTitle })
            XCTAssertTrue(option.perform())
            XCTAssertEqual(votes, [[Data([0])]])
            print("BUTTON-CHECK row=poll names=\(choices.map(\.name)) votes=\(votes.count)")
        }
