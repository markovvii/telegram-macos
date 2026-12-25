import XCTest
import LoomCore
import LoomUI
import PlatformServices
@testable import AIAssistantUI

final class AIAssistantActivityLayerTests: XCTestCase {
    private func image() -> LoomPixelImage {
        var picture = LoomPictureDrawing(size: CGSize(width: 8, height: 8))
        picture.fill(picture.bounds, LoomColor(red: 1, green: 0, blue: 0, alpha: 1))
        return picture.image()!
    }

    func testPlaysAsMediaInTheOverlayWindow() {
        for host in [AIAssistantActivityLayer(), AIAssistantActivityLayer(image: image())] {
            XCTAssertTrue(host.playsMedia)
            XCTAssertTrue(host.playsInBackgroundWindow)
            XCTAssertEqual(host.layer.sublayers?.count, 1)
            host.setPlayable(true)
            host.setPlayable(false)
        }
    }

    func testFinishWithoutMarkCompletesAtOnce() {
        var finished = false
        AIAssistantActivityLayer().finish(mark: nil, markSize: .zero) { finished = true }
        XCTAssertTrue(finished)
    }

    func testMosaicSettlesBeforeCompleting() {
        let done = expectation(description: "settled")
        let start = PlatformClock.now
        let host = AIAssistantActivityLayer(image: image())
        host.finish(mark: nil, markSize: .zero) {
            XCTAssertGreaterThanOrEqual(PlatformClock.now - start, 0.6)
            done.fulfill()
        }
        wait(for: [done], timeout: 3)
    }
}
