#!/usr/bin/env python3
"""Measure the elapsed time between a command and the instrumented image write."""
import json,re,statistics,sys
from pathlib import Path


def elapsed(lines,count=4):
    pattern = re.compile(r"(\d\d):(\d\d):(\d\d)[.,](\d{3}).*?ExportFixture: (copyImage|share|kept (\d+)-app[.])")
    rows = []
    started = None
    for line in lines:
        match = pattern.search(line)
        if not match:
            continue
        h,m,s,f,action,item = match.groups()
        now = ((int(h)*60+int(m))*60+int(s))*1000+int(f)
        if item is None:
            assert started is None
            started = (action, now)
        else:
            assert started and int(item) == len(rows)
            verb,when = started
            assert verb == ("share" if int(item)==3 else "copyImage")
            ms = (now-when)%(86400*1000)
            assert ms < 60000
            rows.append(dict(item=int(item),action=verb,ms=ms))
            started = None
    assert len(rows)==count, ("Missing timing data", lines)
    return rows


def summary(root):
    report = dict(scope="Release sample from command dispatch to the end of test writes, including any JPEG encoding. The system picker is excluded.",sides={})
    for side in ("before","after"):
        rows = [dict(theme=theme,**r) for theme in ("day","night")
                for r in elapsed(json.loads((root/theme/side/"result.json").read_text())["log"])]
        result = dict(rows=rows)
        for action in ("copyImage","share"):
            group = [r["ms"] for r in rows if r["action"]==action]
            result[action] = dict(count=len(group),minimum=min(group),median=statistics.median(group),maximum=max(group))
            print("Release",side,action,result[action])
        report["sides"][side]=result
    (root/"timings.json").write_text(json.dumps(report,indent=2))


if __name__=="__main__":
    summary(Path(sys.argv[1]))
