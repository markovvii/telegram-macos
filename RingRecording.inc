
// Private QA. Only the original renderer and ring are needed to record these inputs.
extension MediaPlayerAudioRendererHeadlessTests {
    func testRecordedOriginalAudioState() {
        func hex(_ a: [UInt8]) -> String { a.isEmpty ? "-" : a.map { String(format: "%02x", $0) }.joined() }
        func bits(_ n: Double) -> String { String(n.bitPattern, radix: 16) }
        for capacity in [0, 1, 8, 13, 16, 19] {
            var ring = PCMRingBuffer(size: capacity)
            var index = 0
            func note(_ command: String, _ detail: String = "-") {
                let (head, count) = ring.unread
                XCTAssertEqual(count, ring.availableBytes)
                XCTAssertGreaterThanOrEqual(count, 0)
                XCTAssertLessThanOrEqual(count, capacity)
                let bytes = PCMRingBuffer.copy(ring.storage, head: head, count: count)
                let answer = "\(count),\(hex(Array(bytes))),\(detail)"
                print("PLAYERQA\tring\tbytes\(capacity)\t\(index)\t\(command)\t\(answer)")
                index += 1
            }
            func enqueue(_ first: Int, _ length: Int, request: Int) {
                let bytes = (first ..< first + length).map { UInt8(truncatingIfNeeded: $0) }
                let slice = Data([0xaa, 0xbb] + bytes).dropFirst(2)
                let previous = ring.availableBytes
                ring.enqueue(slice, count: request)
                note("put,\(request),\(hex(bytes))", "\(ring.availableBytes - previous)")
            }
            func get(_ request: Int, _ room: Int) {
                var out = [UInt8](repeating: 0xcd, count: room)
                let count = ring.dequeue(into: &out, count: request)
                XCTAssertTrue(out.dropFirst(count).allSatisfy { $0 == 0xcd })
                note("get,\(request),\(room)", "\(count):\(hex(out))")
            }
            note("init,\(capacity)")
            get(8, 8)
            enqueue(1, 6, request: 6)
            get(4, 8)
            enqueue(7, 7, request: 7)
            if capacity == 8 {
                XCTAssertEqual(PCMRingBuffer.copy(ring.storage, head: ring.unread.head, count: ring.unread.count), Data([5,6,7,8,9,10,11,12]))
            }
            get(8, 8)
            get(8, 8)
            enqueue(230, 17, request: 14)
            enqueue(247, 6, request: 11)
            get(9, 3)
            ring.drop(2)
            note("drop,2")
            enqueue(252, 10, request: 10)
            ring.drop(100)
            note("drop,100")
            get(4, 0)
            enqueue(64, 4, request: 4)
            ring.clear()
            note("clear")
            enqueue(7, 3, request: 0)
            enqueue(88, 8, request: 16)
            ring.clear()
            note("clear")
            XCTAssertEqual(index, 19)
        }

        // All channels are checked, including the tail zeroed on a partial callback.
        // Freeze the wall clock to observe the real correction after exactly 1000 following callbacks.
        var low = 0, updates = 0
        let clock = PortableMediaClock(now: { [time] in time.now })
        var state = AudioPlayerRendererBufferState(clock: clock, buffer: PCMRingBuffer(size: 4012), lowWaterSize: 12,
                                                    notifyLowWater: { low += 1 }, updatedRate: { updates += 1 })
        state.state = .playing(rate: 1.5, didSetRate: false)
        state.bufferMaxChannelSampleIndex = 1003
        state.buffer.enqueue(pcm(from: 0, count: 1003), count: 4012)
        let context = AudioPlayerRendererBufferContext(state)
        var row = 0
        func note(_ event: String, _ filled: Int) {
            let n = context.with { $0.buffer.availableBytes }
            print("PLAYERQA\tring\tcallback\t\(row)\t\(event)\t\(n),\(filled),\(bits(clock.seconds)),\(bits(clock.rate)),\(low),\(updates)")
            row += 1
        }
        note("start,1003,1.5,12", 0)
        var total = 0
        for n in [1, 998, 1, 1] {
            var bytes = [UInt8](repeating: 0xcc, count: 8)
            var read = 0
            for _ in 0 ..< n {
                let filled = context.render(into: &bytes, count: 4)
                XCTAssertEqual(filled, 4)
                XCTAssertEqual(Data(bytes.prefix(4)), pcm(from: total, count: 1))
                XCTAssertEqual(Array(bytes.suffix(4)), [0xcc, 0xcc, 0xcc, 0xcc])
                total += 1
                read += filled
            }
            note("render,4,\(n)", read)
        }
        XCTAssertEqual(clock.seconds, Double(1000) / 44100)
        XCTAssertEqual(updates, 2)
        XCTAssertEqual(low, 1)
        var bytes = [UInt8](repeating: 0xcc, count: 16)
        let partial = context.render(into: &bytes, count: 16)
        XCTAssertEqual(partial, 8)
        XCTAssertEqual(Data(bytes), pcm(from: 1001, count: 2) + Data(count: 8))
        note("render,16,1", partial)
        let empty = context.render(into: &bytes, count: 16)
        XCTAssertEqual(empty, 0)
        XCTAssertEqual(Data(bytes), Data(count: 16))
        XCTAssertEqual(clock.rate, 0)
        XCTAssertEqual(clock.seconds, Double(1003) / 44100)
        XCTAssertEqual(low, 1)
        note("render,16,1", empty)
        XCTAssertEqual(row, 7)
        print("PLAYERQA-END\tring")
    }
}
