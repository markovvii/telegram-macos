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
