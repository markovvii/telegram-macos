"""Summarize complete wall measurements and per-batch process CPU; never trim outliers."""
from collections import defaultdict
import hashlib, json, math, statistics as stats
from pathlib import Path

ORDER="ABBABAAB"*2
COUNT=96
WARMS=16
WALL=("waiting","clock","seek","play","pause","pcm")
CPU=("seek","toggle","pcm")

def read(text):
    rows={"wall":{},"cpu":{}}
    lines=text.splitlines()
    assert lines.count("PLAYER-BENCH-END\t16\t96\t113")==1
    assert sum("Test Case " in l and "testPlaybackObservations" in l and " passed" in l for l in lines)==1
    assert not any("error:" in l or " failed " in l for l in lines)
    for l in lines:
        if not l.startswith("PLAYER-BENCH\t"): continue
        _,kind,key,data=l.split("\t")
        assert kind in rows and key not in rows[kind]
        values=[int(s) for s in data.split(",")]
        assert len(values)==(COUNT if kind=="wall" else 2) and all(0<x<65_000_000_000 for x in values)
        rows[kind][key]=values
    assert set(rows["wall"])==set(WALL) and set(rows["cpu"])==set(CPU)
    for i in range(COUNT):
        assert rows["wall"]["waiting"][i]<=rows["wall"]["clock"][i]<=rows["wall"]["seek"][i]
    return rows

def metrics(values):
    values=sorted(values)
    return dict(n=len(values),median=stats.median(values),p95=values[math.ceil(.95*len(values))-1],
                minimum=values[0],maximum=values[-1])

def summarize(runs):
    assert [r["side"] for r in runs]==list(ORDER) and len(ORDER)==16
    data={}
    for kind,keys in (("wall",WALL),("cpu",CPU)):
        for key in keys:
            def per_run(row):
                values=row[kind][key]
                return values if kind=="wall" else [values[0]/COUNT]
            sets=[{r["side"]:per_run(r) for r in runs[i:i+2]} for i in range(0,len(runs),2)]
            assert all(set(s)=={"A","B"} for s in sets)
            def pooled(side): return metrics([v for s in sets for v in s[side]])
            a,b=pooled("A"),pooled("B")
            ratios=[100*(stats.median(s["B"])/stats.median(s["A"])-1) for s in sets]
            record=dict(a=a,b=b,delta=100*(b["median"]/a["median"]-1),paired_delta=stats.median(ratios),
                        faster_pairs=sum(r<0 for r in ratios),paired_deltas=ratios)
            if kind=="wall":
                record["p95_delta"]=100*(b["p95"]/a["p95"]-1)
            else:
                del a["p95"],b["p95"]
            data[kind+"_"+key]=record
    return data

def report(runs,proof):
    data=summarize(runs)
    lines=["# Linux Release comparison","",
           "A \x60"+proof["A"]["source"]+"\x60, B \x60"+proof["B"]["source"]+"\x60.",
           "8 matched pairs in \x60"+ORDER+"\x60 order on the same runner. Each process warms up for 16 operations per group and measures 96. No samples discarded.",
           "","## Wall time in microseconds","",
           "|Measurement|A median|B median|Change|A p95|B p95|Change|Median paired change|Faster B pairs|",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for key in WALL:
        r=data["wall_"+key]
        a,b=r["a"],r["b"]
        lines.append(f'|{key}|{a["median"]/1000:.3f}|{b["median"]/1000:.3f}|{r["delta"]:+.1f}%|{a["p95"]/1000:.3f}|{b["p95"]/1000:.3f}|{r["p95_delta"]:+.1f}%|{r["paired_delta"]:+.1f}%|{r["faster_pairs"]}/8|')
    lines+=["","Median and nearest-rank p95 use all 768 measurements per side. Paired changes compare the median of each adjacent A and B pair.",
            "Waiting, clock and seek start at the same seek call and end on receipt of buffering, a new clock and the paused target position. Play and pause reuse the loaded position. PCM measures the unchanged headless output for 441 stereo frames.",
            "","## Process CPU time in microseconds per operation","",
            "|Batch|A median|B median|Change|Median paired change|Faster B pairs|",
            "|---|---:|---:|---:|---:|---:|"]
    for key in CPU:
        r=data["cpu_"+key]
        lines.append(f'|{key}|{r["a"]["median"]/1000:.3f}|{r["b"]["median"]/1000:.3f}|{r["delta"]:+.1f}%|{r["paired_delta"]:+.1f}%|{r["faster_pairs"]}/8|')
    lines+=["","Each CPU sample covers a whole timed batch across all threads, including command dispatch, synthetic decoding, callbacks and validation. Toggle means a play followed by a pause. CPU figures are medians of eight per-operation batch means.",
            "The harness uses the production player and MediaDecodeClient with in-memory synthetic BGRA and PCM data. File decoding, device output, geometry, display latency, launch and teardown are outside the wall measurements."]
    return data,"\n".join(lines)+"\n"

def audit(logs):
    logs=Path(logs)
    runs=[dict(side=side,**read((logs/f"run-{i:02d}-{side}.log").read_text())) for i,side in enumerate(ORDER)]
    proof=json.loads((logs/"release-proof.json").read_text())
    stats,text=report(runs,proof)
    assert stats==json.loads((logs/"statistics.json").read_text())
    assert text==(logs/"summary.md").read_text()
    return text
