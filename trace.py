"""Read the actual XCTest output. Exact comparison of inputs and answers; no expected output is manufactured here."""
from collections import Counter
import difflib, hashlib, sys
from pathlib import Path

def check(kind, rows):
    counts=Counter()
    for row in rows:
        rec, scenario, i, event, output = row.split('\t')
        if rec != kind or int(i) != counts[scenario] or not event or not output:
            raise ValueError(f"Bad or missing row {row}")
        counts[scenario]+=1
    if kind=="player":
        if dict(counts)!={"video":23,"audio":12}: raise ValueError(f"Incomplete player sequences: {counts}")
        inputs=[s.split('\t')[3] for s in rows]
        if inputs.count("render,441")!=2 or set(("hide","show","late,3.125,then,sought,4.125","reject,7.5","advance,0.25,timer")) - set(inputs):
            raise ValueError("Missing position, visibility, termination or sound checks")
    elif kind=="pcm":
        if dict(counts)!={"stereo":23}: raise ValueError(f"Missing stereo checkpoints: {counts}")
        operations=[r.split("\t")[3].split(",")[0] for r in rows]
        expected="open put render pause render advance resume render speed render change-output render flush render put render render render advance put render advance stop"
        if operations!=expected.split(): raise ValueError("Missing PCM sequence")
    elif kind=="ring":
        wanted={f"bytes{cap}":19 for cap in [0,1,8,13,16,19]}
        wanted["callback"]=7
        if dict(counts)!=wanted: raise ValueError(f"Incomplete ring sequences: {counts}")
    elif kind=="buffer":
        minimum={"empty":8,"video":36,"audio":540,"failed":13,"limit":49,"seek":28}
        if counts.keys()!=minimum.keys() or any(counts[k]!=v for k,v in minimum.items()):
            raise ValueError(f"Incomplete buffer sequences: actual {counts} expected {minimum}")
    else: raise ValueError("Unknown group")
    return dict(counts)

def collect(log, kind, name, target):
    lines=log.read_text(errors="replace").splitlines()
    if sum("Test Case " in line and name in line and " passed" in line for line in lines)!=1:
        raise ValueError(f"Missing passed XCTest {name}")
    if lines.count("PLAYERQA-END\t"+kind)!=1:
        raise ValueError(f"Missing final marker for {kind}")
    rows=[line[len("PLAYERQA\t"):] for line in lines if line.startswith("PLAYERQA\t")]
    counts=check(kind,rows)
    target.write_text("\n".join(rows)+"\n")
    print(kind, counts, hashlib.sha256(target.read_bytes()).hexdigest(), flush=True)
    return counts

def compare(left,right):
    a=left.read_text().splitlines()
    b=right.read_text().splitlines()
    for rows in [a,b]: check(rows[0].split("\t")[0],rows)
    if a!=b:
        print("\n".join(list(difflib.unified_diff(a,b,fromfile=str(left),tofile=str(right)))[:80]))
        raise ValueError("Changed inputs or decisions")
    print(f"Identical {len(a)} steps in {left.name} and {right.name}",flush=True)

if __name__=="__main__":
    if len(sys.argv)!=3: raise SystemExit("trace.py reference.tsv replay.tsv")
    compare(*map(Path,sys.argv[1:]))
