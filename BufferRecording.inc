
// Private QA. Appended only to the original DecodedMediaTrackFrameBufferTests.swift
// so the existing Source and Frame are the sole test doubles for the old buffer.
extension DecodedMediaTrackFrameBufferTests {
    func testRecordedBufferDecisions() {
        var indexes = [String: Int]()
        func row(_ track: String, _ input: String, _ output: String) {
            let index = indexes[track, default: 0]
            print("PLAYERQA\tbuffer\t\(track)\t\(index)\t\(input)\t\(output)")
            indexes[track] = index + 1
        }
        func bits(_ n: Double) -> String { String(n.bitPattern, radix: 16) }
        func status(_ value: MediaTrackFrameBufferStatus?) -> String {
            switch value {
            case let .full(until)?: return "full:" + bits(until)
            case let .finished(at)?: return "end:" + bits(at)
            case let .buffering(progress)?: return "wait:" + bits(progress)
            case nil: return "absent"
            }
        }
        func run(_ name: String, _ type: MediaTrackFrameType, _ capacity: Int, _ scale: Int32) {
            let source = Source()
            var notifications = 0, credits = 0
            let q = DecodedMediaTrackFrameBuffer(decodedFrameSource: source, type: type, duration: 8,
                                                  rotationAngle: 0, aspect: 1, maximumDecodedFrames: capacity,
                                                  consumed: { credits += 1 })
            q.statusUpdated = { notifications += 1 }
            func answer(_ input: String, _ result: String = "-") {
                let request = source.requestedUntil.map(bits) ?? "-"
                row(name, input, "\(result),\(request),\(notifications),\(credits),\(q.hasFrames ? 1 : 0),\(q.hasFailed ? 1 : 0)")
                source.requestedUntil = nil
            }
            func sample(_ kind: MediaTrackFrameType, _ i: Int64, _ length: Int64 = 1) -> Frame {
                frame(kind, at: MediaTime(value: i, timescale: scale), duration: MediaTime(value: length, timescale: scale))
            }
            func put(_ kind: MediaTrackFrameType, _ i: Int64, _ length: Int64 = 1, _ explicitEnd: Double? = nil) {
                let item = sample(kind, i, length)
                let end = explicitEnd ?? item.endSeconds
                source.send(.decodedFrame(item, endTime: end))
                answer("put,\(kind == .audio ? "a" : "v"),\(bits(item.positionSeconds)),\(bits(item.durationSeconds)),\(bits(end))")
            }
            func poll(_ time: Double) { answer("poll," + bits(time), status(q.status(at: time))) }
            func pop() {
                switch q.takeFrame() {
                case let .frame(item): answer("pop", "frame:" + bits(item.positionSeconds))
                case .noFrames: answer("pop", "empty")
                case .finished: answer("pop", "finished")
                }
            }
            answer("init,\(type == .audio ? "a" : "v"),\(capacity),\(bits(8))")
            let other: MediaTrackFrameType = type == .audio ? .video : .audio
            pop()
            put(other, 50)
            source.send(.decodedEndOfStream(other))
            answer("eof-other")
            if name == "empty" {
                poll(0)
                source.send(.decodedEndOfStream(type))
                answer("eof")
                poll(1)
                pop()
                XCTAssertEqual(credits, 0)
                return
            }
            let first = sample(type, 0)
            source.primedFrame = first
            answer("prime,\(bits(first.positionSeconds)),\(bits(first.durationSeconds)),\(bits((first.position + first.duration).seconds))")
            poll(0)
            XCTAssertEqual(notifications, 1)
            if name == "video" {
                // Binary fractions place the low-water and stall comparisons exactly on the boundary.
                put(type, 1)
                poll(0)
                poll(Double(1) / 256)
                let stall = Double(1) / 128
                poll(stall.nextDown)
                poll(stall)
                poll(stall.nextUp)
                poll(Double(1) / 256)
                put(type, 2)
                poll(stall)
                put(type, 3, 5)
                put(type, 4)
                XCTAssertEqual(notifications, 4)
                pop()
                put(type, 5)
                poll(0)
                pop()
                pop()
                poll(0)
                pop()
                pop()
                pop()
                poll(0.0625)
                put(type, 13, 1, 0.125)
                put(type, 11)
                poll(0.1)
            } else if name == "audio" {
                for i in 1 ... 256 { put(type, Int64(i)) }
                XCTAssertEqual(notifications, 256)
                for t in [0.0, 0.5, 1.0, 1.5, 1.875, 2.0, 2.55, 2.56] { poll(t) }
                for _ in 0 ..< 256 { pop() }
                XCTAssertEqual(credits, 256)
                pop()
                poll(2.56)
                put(type, 256, 100)
                poll(2.56)
                put(type, 356, 100)
                poll(2.56)
                pop()
                poll(3.55)
            } else {
                put(type, 1)
                source.send(.decodedFailure)
                answer("fail")
                poll(0)
                pop()
                put(type, 2)
                source.send(.decodedEndOfStream(type))
                answer("eof")
                poll(0)
                XCTAssertTrue(q.hasFailed)
                XCTAssertFalse(q.hasFrames)
                return
            }
            source.send(.decodedEndOfStream(type))
            answer("eof")
            poll(0)
            for _ in 0 ..< 3 { pop() }
            poll(10)
        }
        run("empty", .video, 4, 30)
        run("video", .video, 4, 128)
        run("audio", .audio, 256, 100)
        run("failed", .video, 4, 30)
        let candidates: [MediaTrackFrameBufferStatus?] = [
            nil, .buffering(progress: 0.25), .buffering(progress: 0.75),
            .full(until: 1), .full(until: 3), .finished(at: 2), .finished(at: 4)
        ]
        for v in candidates {
            for a in candidates {
                row("limit", "\(status(v)),\(status(a))", status(mediaPlayerLimitingStatus(video: v, audio: a)))
            }
        }
        for hz: Int32 in [24, 30, 60, 120] {
            let f = frame(.video, at: MediaTime(value: 7, timescale: 1), duration: MediaTime(value: 1, timescale: hz))
            for t in [0, f.positionSeconds.nextDown, f.positionSeconds, 7.001, f.endSeconds.nextDown, f.endSeconds, f.endSeconds.nextUp] {
                let result = IsolatedMediaFrameSource.videoSeekTime(for: f, target: t)
                row("seek", "\(bits(f.positionSeconds)),\(bits(f.endSeconds)),\(bits(t))", result.map(bits) ?? "skip")
            }
        }
        print("PLAYERQA-END\tbuffer")
    }
}
