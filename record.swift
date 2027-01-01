
// Private QA extension to the existing renderer suite. Each stream is synthetic signed PCM16.
extension MediaPlayerAudioRendererHeadlessTests {
    func testRecordedPCMOutput() throws {
        var index = 0
        let r = makeRenderer(volume: 0.5)
        func bits(_ n: Double) -> String { String(n.bitPattern, radix: 16) }
        func note(_ event: String, _ detail: String = "-") throws {
            settle(r)
            let out = try output()
            let answer = "\(bits(r.clock.seconds)),\(bits(r.clock.rate)),\(bits(out.speed)),\(bits(Double(out.gain))),\(out.resets),\(out.isRunning ? 1 : 0),\(out.isClosed ? 1 : 0),\(detail)"
            print("PLAYERQA\tpcm\tstereo\t\(index)\t\(event)\t\(answer)")
            index += 1
        }
        // Keep left and right different so a channel swap cannot pass a byte-for-byte comparison.
        func stereo(_ start: Int, _ frames: Int) -> Data {
            var bytes = [UInt8](pcm(from: start, count: frames))
            for i in stride(from: 2, to: bytes.count, by: 4) {
                bytes[i] ^= 0xff
                bytes[i + 1] ^= 0xff
            }
            return Data(bytes)
        }
        func put(_ start: Int, _ packets: Int, end: Bool = false) throws {
            let from = (0 ..< packets).map { start + $0 * 441 }
            let chunks = from.map { i in
                PCMAudioChunk(samples: stereo(i, 441), sampleIndex: Int64(i),
                              startSeconds: Double(i) / 44100, endSeconds: Double(i + 441) / 44100)
            }
            feed(r, Frames(chunks, endsStream: end))
            try note("put,\(start),\(packets),\(end ? 1 : 0)")
        }
        func read(_ count: Int, start: Int, available: Int, advanceAt speed: Double) throws {
            let out = try output()
            let data = Data(out.render(frames: count))
            var expected = stereo(start, available)
            expected.append(Data(count: 4 * (count - available)))
            XCTAssertEqual(out.filled, available * 4)
            XCTAssertTrue(data == expected, "PCM mismatch at \(start), requested \(count) with \(available) available")
            if speed > 0 { time.advance(Double(count) / 44100 / speed) }
            let edges = (Array(data.prefix(4)) + Array(data.suffix(4))).map { String(format: "%02x", $0) }.joined()
            try note("render,\(count),\(bits(speed))", "\(out.filled):\(edges)")
        }
        play(r)
        try note("open,44100,2,0.5")
        try put(0, 8)
        try read(441, start: 0, available: 441, advanceAt: 1)
        play(r, at: 0)
        try note("pause")
        let paused = r.clock.seconds
        try read(64, start: 0, available: 0, advanceAt: 0)
        time.advance(0.5)
        XCTAssertEqual(paused, r.clock.seconds)
        try note("advance,0.5")
        play(r)
        try note("resume")
        try read(441, start: 441, available: 441, advanceAt: 1)
        r.setBaseRate(2)
        try note("speed,2")
        try read(441, start: 882, available: 441, advanceAt: 2)
        let first = try output()
        outputChanged(r)
        XCTAssertTrue(first.isClosed)
        XCTAssertFalse(try output() === first)
        XCTAssertEqual(try output().gain, 0.125)
        XCTAssertEqual(r.clock.rate, 0)
        try note("change-output")
        try read(441, start: 1323, available: 441, advanceAt: 2)
        r.endRequestingFrames()
        r.flushBuffers(at: 30) {}
        try note("flush,30")
        XCTAssertEqual(try output().resets, 1)
        XCTAssertEqual(r.clock.seconds, 30)
        try read(64, start: 0, available: 0, advanceAt: 2)
        let origin = 30 * 44100
        try put(origin, 2)
        try read(441, start: origin, available: 441, advanceAt: 2)
        try read(1024, start: origin + 441, available: 441, advanceAt: 2)
        XCTAssertEqual(r.clock.rate, 0)
        XCTAssertEqual(r.clock.seconds, Double(origin + 882) / 44100)
        try read(64, start: 0, available: 0, advanceAt: 2)
        time.advance(1)
        try note("advance,1")
        XCTAssertEqual(r.clock.seconds, Double(origin + 882) / 44100)
        try put(origin + 882, 1, end: true)
        try read(1024, start: origin + 882, available: 441, advanceAt: 2)
        XCTAssertEqual(r.clock.rate, 2)
        time.advance(0.5)
        try note("advance,0.5")
        XCTAssertGreaterThan(r.clock.seconds, 31)
        let last = try output()
        r.stop()
        try note("stop")
        XCTAssertTrue(last.isClosed)
        XCTAssertEqual(index, 23)
        print("PLAYERQA-END\tpcm")
    }
}
