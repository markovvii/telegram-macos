import Foundation
import LoomApp; import LoomCore
import XCTest
@testable import SettingsUI

final class QrStudioCardPictureTests: QrStudioPictureTestCase {
    func testCardExportPrintsInkAndUsername() throws {
        let line: LoomRecord = ["text": "TELEGRAM", "size": 24, "x": 80, "y": 269.5, "width": 260, "height": 29, "origin": 23.5, "sign": 24, "body": 118, "signTop": 270, "top": 270]
        let card: LoomRecord = ["ink": "#1a334d", "shape": ["M0 0L0 0M300 300L300 300M0 0H150V60H0Z"], "logo": 50, "line": .record(line)]
        let expected = [26, 51, 77]
        let image = try XCTUnwrap(qrStudioCardImage(card, height: 319, plane: nil, scale: 2.0))
        XCTAssertEqual([image.width, image.height], [600, 638])
        let data = try XCTUnwrap(image.qrStudioTestBytes)
        func pixel(_ x: Int, _ y: Int) -> [Int] { (0 ..< 3).map { Int(data[y * image.bytesPerRow + x * 4 + 2 - $0]) } }
        XCTAssertEqual(data[3], 0)
        XCTAssertEqual(pixel(60, 300), [255, 255, 255])
        XCTAssertEqual(pixel(400, 120), [255, 255, 255])
        for (x, y) in [(300, 300), (150, 120)] { for (value, wanted) in zip(pixel(x, y), expected) { XCTAssertLessThanOrEqual(abs(value - wanted), 2) } }
        XCTAssertTrue((538 ..< 600).contains { y in (200 ..< 400).contains { x in zip(pixel(x, y), expected).allSatisfy { abs($0 - $1) <= 2 } } })
    }

    func testCardWithoutACodeAndANameIsStillDrawn() throws {
        let image = try XCTUnwrap(qrStudioCardImage(["ink": "#000000", "shape": [], "logo": 0, "line": .null], height: 300, plane: nil, scale: 1.0))
        XCTAssertEqual([image.width, image.height], [300, 300])
    }
}
