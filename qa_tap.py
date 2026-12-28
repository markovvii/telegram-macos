"""Generate a QA-only copy of Window.swift. stdin is the pinned file, stdout a temporary copy."""
import sys

source = sys.stdin.read()
def patch(old, new):
    global source
    assert source.count(old) == 1, old[:80]
    source = source.replace(old, new)

needle = """            drivesFrames = true
            defer {
                drivesFrames = false"""
hook = r'''            #if os(Linux) && LOOM_CAPTURE
            if CommandLine.arguments.contains("--sample"),
               ProcessInfo.processInfo.environment["TG_OFFLINE_SEED_MESSAGES"] == "1",
               ProcessInfo.processInfo.environment["TG_ISOLATED_PROFILE"] == "menu-measure",
               let expected = ProcessInfo.processInfo.environment["TG_QA_MENU_TAP"],
               expected.hasPrefix("cp"), options.steps.count == 1,
               case let .tap(id) = options.steps[0], id == expected {
                DispatchQueue.main.asyncAfter(deadline: .now() + 10) {
                    perform(.tap(id), at: 0, liveMenu: true)
                }
            }
            #endif
'''
patch(needle, hook + needle)
patch("func perform(_ step: Options.Step, at index: Int) {",
      "func perform(_ step: Options.Step, at index: Int, liveMenu: Bool = false) {")
start = """    case let .tap(id):
        do {
            guard let p = try Desktop.holder(of: id)?.tapPoint(id) else { return }
            press(Double(p.x), Double(p.y), false)
        } catch {
            Desktop.problem = Desktop.problem ?? error
        }"""
patch(start, r'''    case let .tap(id):
        func note(_ status: String) {
            if liveMenu { FileHandle.standardError.write(Data("QA-TAP \(status) \(id)\n".utf8)) }
        }
        do {
            guard let p = try Desktop.holder(of: id)?.tapPoint(id) else { return note("missing") }
            if liveMenu {
                note("begin")
                mouse(0, Float(p.x), Float(p.y), 0, 0, 0)
                mouse(1, Float(p.x), Float(p.y), 1, 1, 0)
                mouse(2, Float(p.x), Float(p.y), 1, 1, 0)
                note("end")
                return
            }
            press(Double(p.x), Double(p.y), false)
        } catch {
            note("refused")
            Desktop.problem = Desktop.problem ?? error
        }''')
sys.stdout.write(source)
