@testable import ClientApp
import LoomCore
import Postbox
import TelegramCore
import XCTest

final class ClientNewsTests: XCTestCase {
    private func entry(_ messages: [Message], group: Int64? = nil) -> EngineFeedEntry {
        let last = messages[messages.count - 1].id
        return EngineFeedEntry(position: EngineFeedPosition(date: 99, peerId: last.peerId, id: last.id), messageIds: messages.map(\.id), groupingKey: group)
    }

    private func resolve(_ entries: [EngineFeedEntry], _ messages: [Message], _ peers: [Peer], hidden: Set<PeerId> = [], settings: ContentSettings = .default) -> [ClientNews.Post] {
        let resolved = NewsResolvedMessages(ids: entries.flatMap(\.messageIds), messages: Dictionary(uniqueKeysWithValues: messages.map { ($0.id, $0) }),
                                            peers: Dictionary(uniqueKeysWithValues: peers.map { ($0.id, $0) }))
        return ClientNews.Post.resolve(entries, in: resolved, hidden: hidden, settings: settings)
    }

    func testAlbumKeepsOneRowInFeedOrderAndOpensItsFirstMessage() {
        let channel = SamplePeers.channel(7)
        let first = SamplePeers.service(.historyCleared, in: channel, by: channel).withUpdatedMedia([])
        let caption = first.withUpdatedId(id: MessageId(peerId: channel.id, namespace: first.id.namespace, id: 2)).withUpdatedText("Clouds")
        let older = first.withUpdatedId(id: MessageId(peerId: channel.id, namespace: first.id.namespace, id: 3)).withUpdatedText("Earlier")
        let album = entry([first, caption], group: 18)
        let posts = resolve([album, entry([older]), album], [older, first, caption], [channel])
        XCTAssertEqual(posts.map(\.target), [first.id, older.id])
        XCTAssertEqual(posts.map(\.body.text), ["Clouds", "Earlier"])
        XCTAssertEqual(posts.first?.date, album.position.date)
        XCTAssertEqual(resolve([album], [caption], [channel]).first?.key, posts.first?.key)
    }

    func testMissingHiddenRestrictedAndServicePostsHaveNoTargets() {
        let channel = SamplePeers.channel(7)
        let service = SamplePeers.service(.historyCleared, in: channel, by: channel)
        let post = service.withUpdatedMedia([]).withUpdatedText("Post")
        let group = ClientSampleChannels.club
        let chat = SamplePeers.service(.historyCleared, in: group, by: group).withUpdatedMedia([])
        let rule = RestrictionRule(platform: "all", reason: "restricted", text: "Unavailable")
        let blocked = post.withUpdatedAttributes([RestrictedContentMessageAttribute(rules: [rule])])
        XCTAssertTrue(resolve([entry([service])], [service], [channel]).isEmpty)
        XCTAssertTrue(resolve([entry([chat])], [chat], [group]).isEmpty)
        XCTAssertTrue(resolve([entry([post])], [], [channel]).isEmpty)
        XCTAssertTrue(resolve([entry([post])], [post], []).isEmpty)
        XCTAssertTrue(resolve([entry([post])], [post], [channel], hidden: [channel.id]).isEmpty)
        XCTAssertTrue(resolve([entry([blocked])], [blocked], [channel]).isEmpty)
        let allowed = ContentSettings(ignoreContentRestrictionReasons: ["restricted"], addContentRestrictionReasons: [])
        XCTAssertEqual(resolve([entry([blocked])], [blocked], [channel], settings: allowed).first?.target, post.id)
    }

    func testSampleTabsRefreshOpenAndReturnToNews() throws {
        let run = try SampleApp(self, opensSettings: false)
        XCTAssertNil(run.app.screens["news"])
        try run.tap("tab-news")
        let news = try XCTUnwrap(run.app.screens["news"])
        func posts() -> [Value] { news.value("posts").asList ?? [] }
        try run.settle("recommended posts") { !posts().isEmpty && !news.value("loading").isTruthy }
        XCTAssertEqual(news.value("tab").asString, "forYou")
        XCTAssertTrue(posts().allSatisfy { $0.fields?["name"]?.asString == "Cloud Diary" })
        XCTAssertEqual(posts().first?.fields?["preview"]?.asString, "Mostly stratus today")
        try run.tap("news-tab-added")
        try run.settle("added posts") { news.value("tab").asString == "added" && !posts().isEmpty }
        let key = try XCTUnwrap(posts().first?.fields?["key"]?.asString)
        try run.tap("news-refresh")
        try run.settle("refreshed posts") { posts().first?.fields?["key"]?.asString == key && !news.value("loading").isTruthy }
        try run.tap("news_post_block_\(key)")
        try run.settle("channel") { run.app.window?.value("chat").fields?["title"]?.asString == "Cloud Diary" }
        try run.tap("tab-chats")
        XCTAssertNil(run.app.screens["news"])
        try run.tap("tab-news")
        try run.settle("return to Added") { run.app.screens["news"]?.value("tab").asString == "added" }
        try run.tap("news-tab-forYou")
        try run.settle("back to For You") { news.value("tab").asString == "forYou" && !posts().isEmpty }
    }
}
