"""Sample-only input for three pages. Use: NamesDoc.py <checkout>. The markup under test isn't touched."""
import sys
from pathlib import Path
root = Path(sys.argv[1]) / "packages"


def swap(path, pairs, to=None):
    text = path.read_text()
    for old, new in pairs:
        assert text.count(old) == 1, (path.name, old, text.count(old))
        text = text.replace(old, new)
    (to or path).write_text(text)


lists = root / "ChatListUI/Sources/ChatListUI/Loom/chatlist.list.loom"
swap(lists, [("            for row in rows.head key row.id {\n", "            for row in sampleHead() + rows.head key row.id {\n"),
             ("func bannerTextInset(icon)", '''func sampleHead() = [
    ["id": "sample-session", "kind": "session", "height": 120, "device": "Pixel 9", "location": "Dubai, UAE"],
    ["id": "sample-grace", "kind": "graceBanner", "height": 78, "close": true],
    ["id": "sample-birthday", "kind": "birthday", "height": 60, "avatars": [], "birthdayCount": 0]
]

func bannerTextInset(icon)''')])
chat = root / "ChatUI/Sources/ChatUI/Loom"
similar = chat / "chat.history.similar.loom"
similar.write_text(similar.read_text().replace('icon: "icon.monoforumLock"', 'icon: "theme:Icon_Monoforum_Lock:white"'))
(chat / "sessions.restricted.loom").write_text('''requires account

import "./chat.history.similar.loom"

on similarChannels(k, id) {}

ZStack(alignment: .topLeading) {
    SimilarChannels(s: ["x": 30, "y": 90, "w": 420, "h": 146, "more": 27, "channels": [
        ["id": "1", "image": "peer:7770002", "title": "Lab Notes", "subscribers": 812],
        ["id": "2", "image": "peer:12884901888", "title": "The Long Experiment With a Long Name", "subscribers": 48200],
        ["id": "3", "image": "peer:7770001", "title": "Daily Samples", "subscribers": 1250000]
    ]], k: 7)
}.fillWidth().fillHeight()
''')
info = root / "PeerInfoUI/Sources/PeerInfoUI/Loom"
swap(info / "peer.info.pill.loom", [
    ('state data = ["w": 0, "h": 0, "outset": 0, "texts": [], "images": [], "glass": nil, "fill": "", "label": "", "radius": 0, "media": []]',
     'state data = ["widget": true, "peerId": "7770002", "avatar": "peer:7770002", "title": "Alice Cooper", "status": "last seen recently", "address": nil, "peer": [:], "liteEmoji": false]'),
    ('meta background = "clear"\n', ""), ("state backEdge = nil", "state backEdge = 80")], info / "sessions.restricted.loom")
print("sample input written")
