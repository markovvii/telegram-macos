meta containerBackground = "listBackground"
meta confirmLayout = "fullHeader"
requires account

let side = 60
let tile = 80
let names = ["menu_schedule_message", "menu_folder_star", "menu_reload", "menu_copy_link", "menu_copy_media", "menu_show_info"]

component Tile(title, count, icon, pill, gray) {
    VStack(spacing: 9, alignment: .center) {
        ZStack(alignment: .bottom) {
            Circle().fill("accent").frame(width: side, height: side).opacity(icon == "" ? 1 : 0.4)
            ContentPill(fill: "background", variant: "tinted") {
                ContentPill(fill: pill, variant: "tinted") {
                    HStack(spacing: 2, alignment: .center) {
                        if icon != "" { Glyph(name: icon, color: "card").frame(width: 10, height: 10) }
                        TintedLabel(text: count, font: 10, ink: "card", weight: "medium").lineLimit(1)
                    }.padding(h: 5).frame(height: 16)
                }.margin(2)
            }.offset(y: 5)
        }.frame(width: side, height: side)
        TintedLabel(text: title, font: 12, ink: icon == "" ? "text" : gray).textAlign(.center).lineLimit(2).frame(width: tile - 8)
    }.justify(.start).frame(width: tile, height: 120)
}

component Row(pill, gray) {
    ContentCard(width: 380, fill: "background", radius: 10, variant: "storyGrid") {
        HStack(spacing: 0) {
            Tile(title: "First channel", count: "12.3K", icon: "", pill: pill, gray: gray)
            Tile(title: "Second channel", count: "845", icon: "", pill: pill, gray: gray)
            Tile(title: "Third channel", count: "1.1M", icon: "", pill: pill, gray: gray)
            Tile(title: "More Channels", count: "+90", icon: "icon.monoforumLock", pill: pill, gray: gray)
        }.padding(h: 10, v: 10)
    }
}

component Banner(gray) {
    VStack(spacing: 2, alignment: .leading) {
        Text(spans: [["text": "Add your birthday!", "size": 13, "weight": "medium", "color": "text"]])
        Text(spans: [["text": "Let your contacts know when you celebrate.", "size": 13, "color": gray]])
    }.padding(10).background("card").frame(width: 380)
}

ZStack(alignment: .topLeading) {
    VStack(spacing: 14, alignment: .leading) {
        Row(pill: "badgeMuted", gray: "grayText").id("shipped")
        Row(pill: "chatBadgeMuted", gray: "secondary").id("named")
        Banner(gray: "grayText").id("banner.shipped")
        Banner(gray: "secondary").id("banner.named")
        HStack(spacing: 10) {
            for name in names key name { Icon(name: "theme:\(name):white", size: 30) }
            Text("as shipped").font(size: 14).color("#ffffff")
        }.padding(10).background("#202024").cornerRadius(24).id("icons.shipped")
        HStack(spacing: 10) {
            for name in names key name { TintedIcon(name: "frames:menu.\(name):still:tint", ink: "#ffffff", size: 30) }
            Text("tinted picture").font(size: 14).color("#ffffff")
        }.padding(10).background("#202024").cornerRadius(24).id("icons.picture")
        HStack(spacing: 10) {
            for name in names key name { Media("frames:menu.\(name):still:tint").frame(width: 30, height: 30).color("#ffffff") }
            Text("media").font(size: 14).color("#ffffff")
        }.padding(10).background("#202024").cornerRadius(24).id("icons.media")
    }.padding(20)
}
