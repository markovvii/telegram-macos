from pathlib import Path
import sys
loom = Path('packages/Loom')
ui = loom/'Sources/LoomUI/Renderer/Screen.swift'
helper=ui.with_name("HostedPointer.swift")
h=helper.read_text()
assert h.count("private var isUnderMenu: Bool")==1
helper.write_text(h.replace("private var isUnderMenu: Bool","var isUnderMenu: Bool"))
s = ui.read_text()
start=s.index("    public func openFocusedMenu() {")
guard="guard painter.menu == nil else { return }"
assert s[start:start+200].count(guard)==1
s=s[:start]+s[start:].replace(guard,'guard painter.menu == nil, !isUnderMenu || ProcessInfo.processInfo.environment["TG_QA_MENU_EVENT"] != "1" else { return }',1)
needle = '''        showMenu(owner, action, local, p)
    }

    public func showMenu'''
assert s.count(needle) == 1
ui.write_text(s.replace(needle, r'''        #if LOOM_PORTABLE
        if CommandLine.arguments.contains("--sample"), ProcessInfo.processInfo.environment["TG_OFFLINE_SEED_MESSAGES"] == "1" {
            let stage = RenderWindows.holding(top).stage
            let withEvent = ProcessInfo.processInfo.environment["TG_QA_MENU_EVENT"] == "1"
            FileHandle.standardError.write(Data("QA-KEY stage=\(stage != nil) event=\(withEvent) host=\(hostingView != nil)\n".utf8))
            if withEvent, let stage {
                return stage.handling(1, placement.apply(p), button: 1, clicks: 1, modifiers: 0) { showMenu(owner, action, local, p) }
            }
        }
        #endif
        showMenu(owner, action, local, p)
    }

    public func showMenu'''))
body=Path('packages/ChatListUI/Sources/ChatListUI/ChatListLoomBody.swift')
b=body.read_text()
old='''                case .menu: self.onMenu?(key, self.screen.loomView?.menuInput ?? Platform.current.input.currentEvent)'''
assert b.count(old)==1
body.write_text(b.replace(old,r'''                case .menu:
                    if CommandLine.arguments.contains("--sample") {
                        FileHandle.standardError.write(Data("QA-ROW secondary=\(self.screen.loomView?.menuInput != nil) current=\(Platform.current.input.currentEvent != nil)\n".utf8))
                    }
                    self.onMenu?(key, self.screen.loomView?.menuInput ?? Platform.current.input.currentEvent)'''))
