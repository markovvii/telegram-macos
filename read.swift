    func testReadOneCode() throws {
        for length in [16, 92, 250, 500, 900, 1180, 1490, 1663] {
            let payload = String(repeating: "a", count: length)
            let document = try LoomScreenSource.bundled(id: "qr.studio", bundle: .module).bundledDocument()
            let libraries = LoomTelegramLibraries.registry()
            func measure(_ value: Value?) -> [Int] {
                guard case let .record(record)? = value else { return [-1] }
                let sizes = record["shape"]?.asList?.map { $0.asString?.utf8.count ?? -1 } ?? []
                return [record["rows"]?.asList?.count ?? 0, sizes.count, sizes.max() ?? 0, sizes.reduce(0, +)]
            }
            libraries.implement("app.qrMatrix") { args in
                let value = QRCode.matrix(args[0].text, level: "Q", scale: 2)
                print("BOUND matrix", length, args[0].text.utf8.count, args[0].text == payload, measure(value))
                return value
            }
            var calls=0
            libraries.implementAction("app.exportCard") { args, _ in
                calls += 1
                let target = args.first?.asString ?? "none"
                let decoded = LoomCardCommand.decode("app.exportCard", args) != nil
                print("BOUND args", length, calls, args.count, target, measure(args.last), decoded)
            }
            let page = LoomRustSession(document: document, initialState: ["contactOnly": true, "contact": ["url": .string(payload)]], libraries: libraries, trust: .app)
            func show(_ step: String) {
                let link = page.value(of: "codeLink")?.asString ?? ""
                var contact = -1
                if case let .record(r)? = page.value(of: "contact") { contact = r["url"]?.asString?.utf8.count ?? -2 }
                let shape = measure(page.value(of: "cardCode"))
                let ready = page.value(of: "codeReady")?.text ?? "nil"
                print("BOUND phase",length,step,contact,link.utf8.count,link == payload,ready,shape, calls,String((page.lastActionError ?? "ok").prefix(100)))
            }
            show("open")
            XCTAssertTrue(page.handle("change", ["contact"]))
            show("change")
            XCTAssertTrue(page.handle("sharePicked", ["share"]))
            show("share")
            if calls == 0 {
                _ = page.flush()
                show("flush")
                page.set("contact", ["url": .string(payload)])
                XCTAssertTrue(page.handle("change", ["contact"]))
                _ = page.flush()
                show("set")
                XCTAssertTrue(page.handle("sharePicked", ["share"], directInput: true))
                _ = page.flush()
                show("direct")
            }
        }
    }

