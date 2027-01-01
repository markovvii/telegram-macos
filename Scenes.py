"""What the pictures show: steps for single pictures and for the live walks."""
FRIEND, SAVED, GROUP, CHANNEL, LAB = 7770002, 7770001, (1 << 32) + 7770100, (2 << 32) + 7770200, (1 << 32) + 7770300
STRESS = (2 << 32) + 7770400
LOADED = dict(TG_OFFLINE_SEED_STRESS="80", TG_OFFLINE_SEED_STRESS_RATE="0", TG_OFFLINE_SEED_STRESS_PEER=str(STRESS))
TABS = dict(TG_OFFLINE_SEED_TABS="1", TG_OFFLINE_SEED_STORIES="1", TG_OFFLINE_SEED_UNREAD="5")
START = ["--wait", 9]


def chat(name, peer, *steps, **more):
    return dict(dict(name=name, open="chat.screen", peer=peer, night=False, steps=START + list(steps)), **more)


def main(name, *steps, **more):
    return dict(dict(name=name, night=False, steps=START + list(steps)), **more)


def first():
    jobs = [main("main"), main("main-night", night=True), main("main-tabs", env=TABS), main("main-tabs-night", env=TABS, night=True),
            main("main-narrow", size="420x700"), main("main-medium", size="640x700"), main("main-wide", size="1700x900"),
            main("main-2x", scale=2), main("main-15x", scale=1.5), main("main-flat", glass="flat"),
            main("main-down", "--scroll", 150, 500, 0, -700, "--wait", 2),
            main("main-search", "--click", 150, 60, "--wait", 2), main("main-search-type", "--click", 150, 60, "--wait", 1, "--type", "the", "--wait", 3),
            main("main-rowmenu", "--menu", 150, 200, "--wait", 2), main("main-rowmenu-night", "--menu", 150, 200, "--wait", 2, night=True),
            main("main-hover", "--hover", 150, 200, "--wait", 1)]
    for theme, night in (("", False), ("-night", True)):
        for name, peer in (("friend", FRIEND), ("lab", LAB), ("group", GROUP), ("channel", CHANNEL), ("saved", SAVED), ("long", 7780000)):
            jobs.append(chat(name + theme, peer, night=night))
        for i in range(1, 4):
            jobs.append(chat(f"lab-up{i}{theme}", LAB, "--scroll", 650, 450, 0, 620 * i, "--wait", 2, night=night))
            jobs.append(chat(f"friend-up{i}{theme}", FRIEND, "--scroll", 650, 450, 0, 620 * i, "--wait", 2, night=night))
        for i in range(0, 14):
            jobs.append(chat(f"stress-{i:02}{theme}", STRESS, *(["--scroll", 650, 450, 0, 690 * i, "--wait", 3] if i else []), night=night, rich=False, env=LOADED))
    for peer, name in ((FRIEND, "friend"), (LAB, "lab"), (CHANNEL, "channel")):
        jobs.append(chat(f"profile-{name}", peer, "--click", 620, 25, "--wait", 4))
        jobs.append(chat(f"profile-{name}-down", peer, "--click", 620, 25, "--wait", 4, "--scroll", 650, 450, 0, -500, "--wait", 2))
    jobs += [chat("lab-2x", LAB, scale=2), chat("friend-2x", FRIEND, scale=2), chat("lab-up1-2x", LAB, "--scroll", 650, 450, 0, 620, "--wait", 2, scale=2),
             chat("lab-narrow", LAB, size="420x700"), chat("lab-medium", LAB, size="700x700"), chat("lab-wide", LAB, size="1700x900"),
             chat("friend-wide", FRIEND, size="1700x900"), chat("friend-narrow", FRIEND, size="420x700"),
             chat("lab-message-menu", LAB, "--menu", 420, 780, "--wait", 3), chat("lab-message-menu-night", LAB, "--menu", 420, 780, "--wait", 3, night=True),
             chat("lab-attach", LAB, "--click", 325, 835, "--wait", 2), chat("lab-dots", LAB, "--click", 975, 25, "--wait", 2),
             chat("lab-typed", LAB, "--click", 600, 835, "--wait", 1, "--type", "Hello **bold** world 😀 and a longer line of text that has to wrap to a second line of the field because it is long enough for that", "--wait", 2),
             chat("lab-rtl", LAB, "--click", 600, 835, "--wait", 1, "--type", "שלום עולם, this is mixed مرحبا بالعالم 123", "--wait", 1, "--key", "enter", "--wait", 3),
             chat("lab-sent", LAB, "--click", 600, 835, "--wait", 1, "--type", "Code ```swift\nlet a = 1\n``` and > quote 中文 日本語 한국어 ไทย हिन्दी 👨‍👩‍👧‍👦🏳️‍🌈👍🏽", "--wait", 1, "--key", "enter", "--wait", 3),
             chat("lab-emoji", LAB, "--click", 930, 835, "--wait", 3), chat("lab-emoji-2", LAB, "--click", 900, 835, "--wait", 3),
             chat("lab-search", LAB, "--key", "ctrl-f", "--wait", 2, "--type", "pinned", "--wait", 2),
             chat("friend-photo", FRIEND, "--scroll", 650, 450, 0, 2000, "--wait", 2, "--click", 430, 300, "--wait", 3),
             main("story", env=TABS, story=7770100), main("story-night", env=TABS, story=7770101, night=True)]
    return jobs


STILLS = {"scenes1": first()}

LIVE = {
    "live-day": dict(steps=[
        ("shot", "start"), ("rest", "main", 4), ("wheelfilm", 150, 500, -12, "list-wheel"), ("shot", "list-down"), ("wheelfilm", 150, 500, 20, "list-wheel-up"),
        ("press", 150, 130), ("film", "open-first", 1.5), ("shot", "first"), ("rest", "first", 4),
        ("press", 150, 200), ("film", "open-second", 1.5), ("shot", "second"), ("rest", "second", 4),
        ("wheelfilm", 650, 450, 15, "chat-wheel"), ("shot", "second-up"), ("wheelfilm", 650, 450, -25, "chat-wheel-down"), ("shot", "second-down"),
        ("click", 600, 835), ("type", "Hello from the walk"), ("shot", "typed"), ("rest", "typed", 4), ("key", "Return"), ("film", "sent", 1.5), ("shot", "sent"),
        ("menu", 850, 780), ("shot", "message-menu"), ("rest", "menu", 3), ("key", "Escape"), ("film", "menu-close", 0.6), ("shot", "menu-closed"),
        ("click", 325, 835), ("shot", "attach"), ("key", "Escape"), ("click", 975, 25), ("shot", "dots"), ("key", "Escape"), ("click", 620, 25), ("film", "profile", 1.0), ("shot", "profile"), ("rest", "profile", 4),
        ("key", "Escape"), ("shot", "back"), ("resize", 640, 700), ("shot", "medium"), ("resize", 420, 700), ("shot", "narrow"), ("resize", 1300, 900), ("shot", "wide"), ("resize", 1000, 860), ("shot", "again"), ("rest", "end", 4)]),
    "live-lab": dict(open="chat.screen", peer=LAB, night=True, scale=2, steps=[
        ("shot", "start"), ("rest", "lab", 4), ("wheelfilm", 650, 450, 10, "wheel"), ("shot", "up-1"), ("wheelfilm", 650, 450, 10, "wheel2"), ("shot", "up-2"), ("rest", "up", 4),
        ("wheel", 650, 450, 20), ("shot", "top"), ("wheelfilm", 650, 450, -40, "down"), ("shot", "bottom"), ("click", 930, 835), ("shot", "emoji"), ("rest", "emoji", 4), ("key", "Escape"), ("shot", "emoji-closed")]),
}


def shots(prefix, *steps):
    return [step if isinstance(step, tuple) else ("shot", f"{prefix}-{step}") for step in steps]


def sweep(prefix, x, rows):
    found = []
    for y in rows:
        found += [("click", x, y), ("wait", 0.7), ("shot", f"{prefix}-{y:03}")]
    return found


LIVE.update({
    "live-settings": dict(steps=[
        ("press", 247, 816), ("film", "tab-settings", 1.0), ("shot", "settings"), ("rest", "settings", 4)]
        + sweep("row", 150, range(150, 780, 34))
        + [("wheelfilm", 150, 500, -20, "wheel"), ("shot", "settings-down")] + sweep("down", 150, range(90, 780, 34)) + [("rest", "end", 4)]),
    "live-settings-night": dict(night=True, scale=1.5, steps=[
        ("click", 247, 816), ("shot", "settings")] + sweep("row", 150, range(150, 780, 68))
        + [("wheel", 650, 500, -30), ("shot", "sub-down"), ("press", 121, 816), ("film", "tab-calls", 1.0), ("shot", "calls"), ("press", 59, 816), ("film", "tab-contacts", 1.0), ("shot", "contacts"),
           ("click", 150, 60), ("type", "ali"), ("wait", 1), ("shot", "contacts-search"), ("key", "Escape"), ("press", 184, 816), ("film", "tab-chats", 1.0), ("shot", "chats"), ("rest", "end", 4)]),
    "live-profile": dict(open="chat.screen", peer=FRIEND, steps=[
        ("shot", "chat"), ("press", 420, 25), ("film", "open", 1.2), ("shot", "friend"), ("rest", "profile", 4), ("wheelfilm", 650, 600, -8, "wheel"), ("shot", "friend-down-1"), ("wheel", 650, 600, -12), ("shot", "friend-down-2"), ("wheel", 650, 600, -40), ("shot", "friend-down-3"),
        ("wheelfilm", 650, 600, 60, "wheel-up"), ("shot", "friend-up"), ("resize", 1500, 860), ("shot", "friend-wide"), ("resize", 640, 860), ("shot", "friend-medium"), ("resize", 1000, 860),
        ("key", "Escape"), ("film", "close", 0.6), ("shot", "closed"), ("press", 150, 200), ("wait", 2), ("shot", "lab"), ("press", 420, 25), ("film", "open-group", 1.2), ("shot", "group"), ("wheel", 650, 600, -12), ("shot", "group-down"), ("wheel", 650, 600, -60), ("shot", "group-end"), ("key", "Escape"), ("shot", "group-closed"), ("rest", "end", 4)]),
    "live-media": dict(open="chat.screen", peer=FRIEND, steps=[
        ("wheel", 650, 450, 40), ("wait", 1), ("shot", "top"), ("press", 450, 220), ("film", "open", 1.2), ("shot", "viewer"), ("rest", "viewer", 4), ("move", 500, 700), ("press", 500, 400), ("film", "after-click", 0.8), ("shot", "after-click"),
        ("key", "Right"), ("film", "right", 0.8), ("shot", "right"), ("key", "Right"), ("wait", 1), ("shot", "right-2"), ("rest", "right-2", 4), ("key", "Left"), ("wait", 1), ("shot", "left"), ("key", "ctrl+plus"), ("wait", 1), ("shot", "zoom"), ("wheel", 500, 400, 5), ("shot", "zoom-wheel"), ("menu", 500, 400), ("shot", "viewer-menu"), ("key", "Escape"), ("wait", 0.5),
        ("key", "Escape"), ("film", "close", 0.8), ("shot", "closed"), ("key", "Escape"), ("wait", 1), ("shot", "closed-2"), ("press", 500, 700), ("film", "video-open", 1.5), ("shot", "video"), ("wait", 2), ("move", 520, 720), ("shot", "video-bar"), ("rest", "video", 3), ("key", "space"), ("wait", 1), ("shot", "video-paused"), ("rest", "video-paused", 3), ("key", "Escape"), ("wait", 1), ("shot", "end")]),
    "live-compose": dict(open="chat.screen", peer=LAB, steps=[
        ("click", 600, 835), ("type", "First line of text :smile"), ("wait", 1), ("shot", "suggest"), ("rest", "suggest", 3), ("key", "Escape"), ("key", "ctrl+a"), ("shot", "selected"), ("menu", 400, 835), ("shot", "field-menu"), ("key", "Escape"), ("wait", 0.5), ("key", "ctrl+b"), ("shot", "bold"), ("key", "End"), ("key", "shift+Return"), ("type", "second"), ("key", "shift+Return"), ("type", "third"), ("film", "grow", 0.3), ("shot", "three-lines"),
        ("key", "ctrl+a"), ("key", "BackSpace"), ("wait", 0.5), ("shot", "emptied"), ("type", "@"), ("wait", 1), ("shot", "mention"), ("key", "BackSpace"), ("type", "/"), ("wait", 1), ("shot", "slash"), ("key", "BackSpace"), ("type", "https://example.org/orbit"), ("wait", 2), ("shot", "link"), ("key", "ctrl+a"), ("key", "BackSpace"),
        ("type", "Mine to edit"), ("key", "Return"), ("wait", 1), ("key", "Up"), ("wait", 1), ("shot", "edit"), ("type", " now"), ("shot", "edit-typed"), ("key", "Escape"), ("wait", 0.5), ("shot", "edit-escaped"),
        ("double", 560, 660), ("wait", 0.8), ("shot", "reply"), ("key", "Escape"), ("wait", 0.5), ("drag", 540, 648, 700, 668), ("shot", "text-selected"), ("key", "Escape"), ("wait", 0.5),
        ("press", 918, 828), ("film", "emoji-open", 1.0), ("shot", "emoji"), ("wheelfilm", 770, 600, -10, "emoji-wheel"), ("shot", "emoji-down"), ("press", 769, 763), ("film", "stickers", 1.2), ("shot", "stickers"), ("press", 827, 763), ("film", "gifs", 1.2), ("shot", "gifs"), ("press", 709, 763), ("film", "back-emoji", 1.0), ("shot", "emoji-again"), ("click", 745, 310), ("type", "cat"), ("wait", 1.5), ("shot", "emoji-search"), ("key", "Escape"), ("wait", 0.8), ("key", "Escape"), ("wait", 0.8), ("shot", "emoji-closed"), ("rest", "end", 4)]),
    "live-select": dict(open="chat.screen", peer=LAB, night=True, steps=[
        ("menu", 420, 420), ("shot", "menu-photo-note"), ("rest", "menu-rest", 4), ("key", "Escape"), ("wait", 0.5), ("menu", 420, 385), ("shot", "menu-second"), ("rest", "menu-rest-2", 4), ("key", "Escape"), ("wait", 0.5),
        ("drag", 450, 450, 700, 560), ("shot", "dragged"), ("key", "Escape"), ("wait", 0.8), ("shot", "after-escape"), ("click", 924, 32), ("type", "pinned"), ("wait", 1.5), ("shot", "search"), ("key", "Return"), ("wait", 1), ("shot", "search-next"), ("key", "Escape"), ("wait", 1), ("shot", "search-closed"),
        ("press", 885, 32), ("wait", 1.2), ("shot", "pins"), ("rest", "pins", 3), ("key", "Escape"), ("wait", 1), ("shot", "end")]),
    "live-folders": dict(env=TABS, steps=[
        ("shot", "start"), ("rest", "start", 4), ("press", 30, 110), ("film", "people", 0.8), ("shot", "people"), ("press", 30, 170), ("film", "groups", 0.8), ("shot", "groups"), ("press", 30, 40), ("wait", 0.8), ("menu", 30, 110), ("shot", "folder-menu"), ("key", "Escape"), ("wait", 0.5), ("press", 30, 830), ("wait", 1.5), ("shot", "folder-settings"), ("key", "Escape"), ("wait", 1),
        ("press", 150, 120), ("film", "archive", 1.0), ("shot", "archive"), ("key", "Escape"), ("wait", 1), ("shot", "archive-closed"), ("press", 112, 25), ("film", "stories", 1.0), ("shot", "stories-open"), ("wheel", 220, 400, 6), ("shot", "stories-wheel"), ("press", 130, 60), ("wait", 2), ("shot", "story"), ("rest", "story", 3), ("key", "Right"), ("film", "story-next", 1.0), ("shot", "story-next"), ("key", "Escape"), ("wait", 1), ("shot", "story-closed"),
        ("press", 275, 25), ("film", "compose", 0.8), ("shot", "compose"), ("rest", "compose", 3), ("key", "Escape"), ("wait", 0.8), ("shot", "end"), ("rest", "end", 4)]),
    "live-stress": dict(open="chat.screen", peer=STRESS, env=LOADED, steps=[
        ("shot", "start"), ("rest", "start", 4)] + [s for i in range(1, 12) for s in (("wheel", 650, 450, 9), ("wait", 1.2), ("shot", f"up-{i:02}"))]
        + [("wheelfilm", 650, 450, 12, "wheel-up"), ("wait", 1), ("wheelfilm", 650, 450, -12, "wheel-down"), ("rest", "end", 4), ("click", 660, 25), ("wait", 1), ("shot", "player"), ("click", 760, 86), ("wait", 1.5), ("shot", "pinned-pressed")]),
})


LOOK = [("click", 578, 430), ("wait", 1), ("shot", "minimalist"), ("press", 150, 130), ("wait", 2), ("shot", "lab"), ("wheel", 650, 450, 9), ("shot", "lab-1"), ("wheel", 650, 450, 9), ("shot", "lab-2"), ("wheel", 650, 450, 30), ("shot", "lab-3"),
        ("menu", 420, 420), ("shot", "lab-menu"), ("key", "Escape"), ("wait", 0.5), ("press", 150, 60), ("wait", 2), ("shot", "friend"), ("wheel", 650, 450, 9), ("shot", "friend-1"), ("wheel", 650, 450, 30), ("shot", "friend-2"), ("rest", "end", 4)]
LIVE.update({
    "live-simple": dict(steps=LOOK),
    "live-simple-night": dict(night=True, steps=LOOK),
    "live-tip": dict(open="chat.screen", peer=STRESS, env=LOADED, steps=[("click", 378, 36), ("move", 500, 70), ("move", 520, 54), ("wait", 0.6), ("shot", "tip-1"), ("move", 560, 52), ("wait", 0.6), ("shot", "tip-2"), ("move", 620, 56), ("wait", 0.6), ("shot", "tip-3")]),
    "live-tip-night": dict(open="chat.screen", peer=STRESS, env=LOADED, night=True, scale=2, steps=[("click", 378, 36), ("move", 500, 70), ("move", 520, 54), ("wait", 0.6), ("shot", "tip-1"), ("move", 560, 52), ("wait", 0.6), ("shot", "tip-2"), ("move", 620, 56), ("wait", 0.6), ("shot", "tip-3")]),
    "live-tabs": dict(open="chat.screen", peer=LAB, steps=[
        ("press", 868, 32), ("film", "pins-open", 1.0), ("shot", "pins"), ("wheel", 650, 450, 6), ("shot", "pins-up"), ("key", "Escape"), ("wait", 1), ("shot", "pins-closed"),
        ("press", 59, 816), ("film", "contacts", 1.0), ("shot", "contacts"), ("press", 150, 130), ("wait", 1.5), ("shot", "contact-open"), ("press", 121, 816), ("film", "calls", 1.0), ("shot", "calls"), ("press", 184, 816), ("wait", 1),
        ("press", 275, 25), ("film", "compose", 1.0), ("shot", "compose"), ("press", 150, 100), ("wait", 1.5), ("shot", "compose-first"), ("key", "Escape"), ("wait", 1), ("shot", "compose-back"), ("key", "Escape"), ("wait", 1), ("shot", "compose-closed"),
        ("press", 242, 25), ("wait", 1.5), ("shot", "shield"), ("key", "Escape"), ("wait", 1), ("key", "ctrl+k"), ("wait", 1), ("shot", "ctrl-k"), ("key", "Escape"), ("wait", 1), ("shot", "end"), ("rest", "end", 4)]),
})


LIVE.update({
    "live-viewer": dict(open="chat.screen", peer=FRIEND, steps=[
        ("wheel", 650, 450, 40), ("wait", 1), ("press", 450, 220), ("wait", 0.3), ("root", "opening"), ("wait", 2), ("root", "viewer"), ("key", "Right"), ("wait", 1.5), ("root", "right"), ("key", "Right"), ("wait", 1.5), ("root", "right-2"), ("wait", 1), ("key", "space"), ("wait", 1), ("root", "paused"), ("key", "Left"), ("wait", 1.5), ("root", "left"),
        ("key", "ctrl+equal"), ("wait", 1.2), ("root", "zoom"), ("menu", 500, 400), ("root", "viewer-menu"), ("key", "Escape"), ("wait", 1), ("root", "menu-closed"), ("key", "Escape"), ("wait", 1.5), ("root", "closed")]),
    "live-viewer-night": dict(open="chat.screen", peer=FRIEND, night=True, scale=2, steps=[
        ("wheel", 650, 450, 40), ("wait", 1), ("press", 450, 220), ("wait", 2), ("root", "viewer"), ("key", "Right"), ("wait", 1.5), ("root", "right"), ("key", "Right"), ("wait", 1.5), ("root", "right-2"), ("key", "Escape"), ("wait", 1.5), ("root", "closed")]),
    "live-panel": dict(open="chat.screen", peer=LAB, steps=[
        ("press", 918, 828), ("film", "emoji-open", 1.0), ("shot", "emoji"), ("click", 745, 310), ("type", "cat"), ("wait", 1.5), ("shot", "emoji-search"), ("key", "ctrl+a"), ("key", "BackSpace"), ("wait", 1), ("press", 769, 763), ("film", "stickers", 1.2), ("shot", "stickers"), ("press", 827, 763), ("film", "gifs", 1.2), ("shot", "gifs"), ("press", 709, 763), ("film", "back-emoji", 1.0), ("shot", "emoji-again"), ("press", 600, 200), ("wait", 1), ("shot", "panel-closed"),
        ("double", 560, 660), ("wait", 0.8), ("shot", "reply"), ("key", "Escape"), ("wait", 0.5), ("drag", 540, 648, 700, 668), ("shot", "text-selected"), ("key", "Escape"), ("wait", 0.5), ("press", 325, 835), ("film", "attach-open", 0.8), ("shot", "attach"), ("key", "Escape"), ("wait", 0.5), ("press", 964, 32), ("wait", 0.8), ("shot", "dots"), ("key", "Escape"), ("rest", "end", 4)]),
})


LIVE.update({
    "live-colors": dict(open="sessions.restricted", steps=[("wait", 2), ("shot", "colors")]),
    "live-colors-night": dict(open="sessions.restricted", night=True, scale=2, steps=[("wait", 2), ("shot", "colors")]),
    "live-pointer": dict(open="chat.screen", peer=FRIEND, steps=[
        ("wheel", 650, 450, 40), ("wait", 1), ("press", 450, 220), ("wait", 1.5), ("move", 480, 1150), ("move", 499, 1200), ("wait", 0.8), ("root", "photo-1200"), ("move", 499, 1260), ("wait", 0.8), ("root", "photo-1260"), ("wait", 6), ("root", "photo-idle"),
        ("key", "Right"), ("wait", 1), ("move", 480, 1210), ("wait", 0.8), ("root", "second"), ("key", "Right"), ("wait", 1.2), ("move", 470, 1100), ("move", 499, 1180), ("wait", 0.8), ("root", "video"), ("move", 499, 1250), ("wait", 0.8), ("root", "video-low"), ("key", "space"), ("wait", 0.8), ("root", "video-paused"), ("wait", 5), ("root", "video-idle"), ("move", 480, 1190), ("wait", 0.8), ("root", "video-back"), ("key", "Escape"), ("wait", 1.5), ("root", "closed")]),
})

HEADS = ["passkeys.suspiciousrevoke", "fragment.collectible", "premium.privacy_upsell", "hiddenchats.about", "business.links", "business.chatbot", "channel.discussion", "gigagroup.landing",
         "settings.phone.intro", "passkeys.frozenaccount", "settings.autoremove", "settings.folders", "affiliate.programs", "stars.giftcraft.info", "stars.giftabout", "discussion.set", "channel.discussion.set",
         "channel.suggestpost", "business.quickreplies", "business.location", "calls.groupcall", "premium.boarding", "community.private_chat", "stars.promo", "alerts.lockdown_confirm"]
LIVE.update({"live-head-" + page: dict(open=page, steps=[("shot", "a"), ("wait", 0.7), ("shot", "b")]) for page in HEADS})
LIVE["live-video"] = dict(open="chat.screen", peer=FRIEND, steps=[
    ("wheel", 650, 450, 40), ("wait", 1), ("press", 450, 220), ("wait", 1.5), ("key", "Right"), ("wait", 0.8), ("key", "Right"), ("wait", 1.2),
    ("move", 480, 370), ("move", 493, 381), ("wait", 0.6), ("root", "bar"), ("key", "space"), ("wait", 0.6), ("move", 500, 385), ("wait", 0.5), ("root", "bar-paused"), ("wait", 6), ("root", "bar-idle")])
LIVE.update({
    "live-list": dict(steps=[("wait", 1), ("shot", "list")]),
    "live-list-night": dict(night=True, scale=2, steps=[("wait", 1), ("shot", "list")]),
    "live-page": dict(open="sessions.restricted", steps=[("wait", 1), ("shot", "page")]),
    "live-page-night": dict(open="sessions.restricted", night=True, scale=2, steps=[("wait", 1), ("shot", "page")]),
})
