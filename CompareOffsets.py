from pathlib import Path
src=Path("app/packages/ChatListUI/Sources/ChatListUI/ChatListKeyboardSelection.swift")
s=src.read_text()
needle="        traceFit(1, view, key, CGFloat(highlightStep ?? 0))"
assert s.count(needle)==1
s=s.replace(needle,needle+"""
        let experiment = ProcessInfo.processInfo.environment["TG_FIT_CHOICE"] ?? ""
        if experiment == "before", let step = highlightStep, abs(step) > 1 {
            onScrolledAway?(step > 0)
            view.updateNow()
        }""")
needle="        traceFit(2, view, key, CGFloat(highlightStep ?? 0))"
assert s.count(needle)==1
s=s.replace(needle,needle+"""
        if let step = highlightStep, abs(step) > 1, experiment != "stock" {
            let list = view.scrollElement(id: ChatListLoomBody.rowScope)
            let place = list.flatMap { view.contentOffset(of: key, in: $0) }
            traceFit(3, view, key, place ?? -1000)
            if experiment == "before" { return }
            if experiment != "force" {
                onScrolledAway?(step > 0)
                view.updateNow()
            }
            guard let new = view.scrollElement(id: ChatListLoomBody.rowScope) else { return }
            let target = view.contentOffset(of: key, in: new)
            traceFit(4, view, key, target ?? -1000)
            if experiment == "request" {
                view.revealRow(key, within: ChatListLoomBody.rowScope, topInset: topInset, direction: step.signum(), previous: previous)
            } else if experiment == "max" {
                view.scroll(new, toOffset: step > 0 ? new.maxScrollOffset : 0, animated: false)
            } else if let target {
                if experiment == "force" { onScrolledAway?(new.clampedScrollOffset(target - topInset) > new.frame.height) }
                view.scroll(new, toOffset: target - topInset, animated: false)
            }
            traceFit(5, view, key, CGFloat(new === list ? 1 : 0))
            view.updateNow()
            traceFit(6, view, key, topInset)
            return
        }""")
src.write_text(s)
k=Path('checks/ListEnd.py')
s=k.read_text()
assert s.count('env["TG_TEST_FIT"] = "1"')==1
k.write_text(s.replace('env["TG_TEST_FIT"] = "1"', 'env["TG_TEST_FIT"] = "1"\n    env["TG_FIT_CHOICE"] = spec["case"]'))
