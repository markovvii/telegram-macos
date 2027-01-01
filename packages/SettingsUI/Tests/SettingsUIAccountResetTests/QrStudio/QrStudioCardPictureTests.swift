import Foundation
import FoundationUtils
import InputDataUI
import LoomApp; import LoomCore
import LoomTelegram
import LoomTelegramAPI
import TelegramUtils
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

    func testLargestCodePrintsEveryModule() throws {
        let payload = String(repeating: "a", count: 1663)
        let matrix = try XCTUnwrap(QRCodeEncoder(payload, correction: .quartile))
        XCTAssertEqual(matrix.size, 177)
        let document = try LoomScreenSource.bundled(id: "qr.studio", bundle: .module).bundledDocument()
        let libraries = LoomTelegramLibraries.registry()
        libraries.implement("app.qrMatrix") { QRCode.matrix($0[0].text, level: "Q", scale: 2) }
        var exports: [LoomCardCommand?] = []
        libraries.implementAction("app.exportCard") { args, _ in exports.append(LoomCardCommand.decode("app.exportCard", args)) }
        let page = LoomRustSession(document: document, initialState: ["contactOnly": true], libraries: libraries, trust: .app)
        func export() {
            XCTAssertTrue(page.handle("change", ["contact"]))
            XCTAssertNil(page.lastActionError)
            for item in ["share", "saveImage", "copyImage"] {
                XCTAssertTrue(page.handle("sharePicked", [.string(item)]))
                XCTAssertNil(page.lastActionError)
            }
        }
        export()
        XCTAssertEqual(page.value(of: "codeReady"), .bool(true))
        XCTAssertTrue(exports.isEmpty)
        page.set("contact", ["url": .string(payload)])
        export()
        guard exports.count == 3, case let .export(.share, link, card)? = exports[0],
              case let .export(.save, savedLink, savedCard)? = exports[1],
              case let .export(.copy, copiedLink, copiedCard)? = exports[2] else { return XCTFail("Missing exported card") }
        XCTAssertEqual([savedLink, copiedLink], [link, link])
        XCTAssertEqual([savedCard, copiedCard], [card, card])
        XCTAssertEqual(link, payload)
        XCTAssertEqual(card["shape"]?.asList?.count, 14)
        let image = try XCTUnwrap(qrStudioCardImage(card, height: 319, plane: nil, scale: 4.425))
        let data = try XCTUnwrap(image.qrStudioTestBytes)
        guard image.width > 1103, image.height > 1103 else { return XCTFail("Truncated card") }
        for y in 0 ..< matrix.size {
            for x in 0 ..< matrix.size where hypot(Double(x) - 88, Double(y) - 88) > 25 {
                if [0, 6, 170, 176].contains(x), [0, 6, 170, 176].contains(y) { continue }
                let offset = (223 + y * 5) * image.bytesPerRow + (223 + x * 5) * 4
                XCTAssertEqual(data[offset] < 128, matrix[x, y], "\(x) \(y)")
            }
        }
    }

    func testCardWithoutACodeAndANameIsStillDrawn() throws {
        let image = try XCTUnwrap(qrStudioCardImage(["ink": "#000000", "shape": [], "logo": 0, "line": .null], height: 300, plane: nil, scale: 1.0))
        XCTAssertEqual([image.width, image.height], [300, 300])
    }
}
