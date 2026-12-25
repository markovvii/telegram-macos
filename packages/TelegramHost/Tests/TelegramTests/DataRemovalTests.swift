import Foundation
import PlatformServices
@testable import TelegramStart
import XCTest

final class DataRemovalArgumentsTests: XCTestCase {
    func testOnlyAnUnambiguousRequestSelectsAFolder() throws {
        let path = FileManager.default.temporaryDirectory.appendingPathComponent("two words").path
        XCTAssertEqual(try TelegramStart.removalFolder(["--remove-data"]), TelegramStart.home)
        for arguments in [["--remove-data", "--root", path], ["--root", path, "--remove-data"]] {
            XCTAssertEqual(try TelegramStart.removalFolder(arguments), URL(fileURLWithPath: path))
        }
        for arguments in [["--remove-data", "--root"], ["--root", "--remove-data"], ["--root", "--remove-data", path],
                          ["--root", "", "--remove-data"], ["--remove-data", "--root", " "], ["--remove-data", "--root", "--night"],
                          ["--root", path, "--root", path, "--remove-data"], ["--remove-data", "--remove-data"],
                          ["--remove-data", "--root=" + path], ["--install-update", "--remove-data"],
                          ["--remove-data", "tg://open"], ["--root", "TG://open", "--remove-data"], ["--remove-data", "--", "tg://open"]] {
            XCTAssertThrowsError(try TelegramStart.removalFolder(arguments), "\(arguments)")
        }
    }

    func testLinksAndArgumentsAfterTheSeparatorCannotRequestRemoval() throws {
        for arguments in [[], ["--root", "app"], ["tg://resolve?domain=--remove-data"], ["--", "--remove-data"],
                          ["--root", "app", "--", "tg://open", "--remove-data", "--root", "other"]] {
            XCTAssertNil(try TelegramStart.removalFolder(arguments), "\(arguments)")
        }
    }
}

final class DataRemovalTests: XCTestCase {
    private let folder = FileManager.default.temporaryDirectory.appendingPathComponent("data-removal-" + UUID().uuidString), keyring = DatabaseKeyTests.Keyring()
    private var warnings: [String] = []

    override func setUpWithError() throws {
        try FileManager.default.createDirectory(at: folder.appendingPathComponent("account-1/postbox"), withIntermediateDirectories: true)
        for name in ["telegram.folder", "account-1/postbox/db", "wallet.secrets"] { try Data("x".utf8).write(to: folder.appendingPathComponent(name)) }
        try keyring.add(Data([1]), service: DatabaseKey.service, account: "another folder")
        _ = try DatabaseKey.open(in: folder, secrets: keyring) { XCTFail($0) }
    }

    override func tearDown() { try? FileManager.default.removeItem(at: folder) }

    private func remove() throws { try DataRemoval.remove(folder, secrets: keyring) { warnings.append($0) } }

    private func contents() throws -> Set<String> { Set(try FileManager.default.subpathsOfDirectory(atPath: folder.path)) }

    func testTheFolderAndItsKeyGoAndTheKeyOfAnotherFolderStays() throws {
        XCTAssertEqual(keyring.kept.count, 2)
        try remove()
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.path))
        XCTAssertEqual(Array(keyring.kept.keys), ["another folder"])
        XCTAssertNoThrow(try remove())
        XCTAssertEqual(warnings, [])
    }

    func testAFolderThatTelegramDidNotMakeStays() throws {
        try FileManager.default.removeItem(at: folder.appendingPathComponent("telegram.folder"))
        let before = try contents()
        XCTAssertThrowsError(try remove()) { XCTAssertEqual($0 as? DataRemoval.Failure, .foreign(folder.path)) }
        XCTAssertEqual(try contents(), before)
        XCTAssertEqual(keyring.kept.count, 2)
    }

    func testNothingIsRemovedWhileTelegramRuns() throws {
        let running = try XCTUnwrap(PlatformFileLock.hold(folder.appendingPathComponent("lock").path)), before = try contents()
        defer { withExtendedLifetime(running) {} }
        XCTAssertThrowsError(try remove()) { XCTAssertTrue($0 is StartAccounts.AlreadyRunning) }
        XCTAssertEqual(try contents(), before)
        XCTAssertEqual(keyring.kept.count, 2)
    }

    func testTheAccountsGoAlsoWhenTheKeyringDoesNotAnswer() throws {
        keyring.failure = .unavailable
        try remove()
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.path))
        XCTAssertEqual(warnings.count, 1)
    }
}
