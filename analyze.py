"""Aggregate independent paint bounds, current damage and the visible overlay."""
import json, sys, statistics
from pathlib import Path
from collections import defaultdict, Counter

def area(rectangles):
    boxes=set((x,y,x+w,y+h) for x,y,w,h in rectangles if min(w,h)>0)
    if not boxes: return 0
    left=min(b[0] for b in boxes)
    top=min(b[1] for b in boxes)
    right=max(b[2] for b in boxes)
    bottom=max(b[3] for b in boxes)
    if (left,top,right,bottom) in boxes:
        return (right-left)*(bottom-top)
    edges=sorted({x for a,_,b,_ in boxes for x in (a,b)})
    total=0.
    for a,b in zip(edges,edges[1:]):
        ys=sorted((t,d) for l,t,r,d in boxes if l<=a and r>=b)
        end=top
        for t,d in ys:
            if d>end:total+=(b-a)*(d-max(t,end))
            end=max(d,end)
    return total

def parsed(line):
    _,time,whole,*items=line.split()
    data=defaultdict(list)
    for token in items:
        k,*box=token.split(',')
        data[int(k)].append(tuple(map(float,box)))
    assert len(data[10])==1
    x,y,w,h=data[10][0]
    def measured(kinds):
        bounded=[]
        for k in kinds:
            for a,b,c,d in data[k]:
                l,t=max(x,a),max(y,b)
                bounded.append((l,t,min(x+w,a+c)-l,min(y+h,b+d)-t))
        return round(100*area(bounded)/(w*h),4)
    return dict(t=int(time),whole=int(whole),calls=sum(len(data[i]) for i in range(10)),
                current=measured([11]),previous=measured([12]),shown=measured([13]),
                painted=measured(range(10)),images=len(data[4]),paths=len(data[2]),text=len(data[3]),
                viewport=[x,y,w,h],regions=data[13][:12])

def analyze(root):
    events=[json.loads(line) for line in (root/'events.jsonl').read_text().splitlines()]
    targets=next(e['labels'] for e in events if e['event']=='targets')
    intervals=[]
    prior='start'
    for e in events:
        if e['event']=='settled':begin=e['at']
        if e['event']=='move':
            move=e
            if prior=='start':intervals.append((begin,e['at'],'at rest',''))
        if e['event']=='stop':
            assert move['index']==e['index']
            name=move['name']
            intervals.append((move['at'],e['at'],prior,name))
            prior=name
    assert len(intervals)>=6
    stages=[]
    frames=[]
    icons=defaultdict(list)
    with (root/'plain.txt').open(errors='replace') as f:
        for line in f:
            if line.startswith('QA-STAGE '):stages.append(line.strip())
            if line.startswith('QA-DRAW '):
                stamp=int(line.split(' ',2)[1])
                if intervals[0][0]<=stamp<=intervals[-1][1]:frames.append(parsed(line))
            if line.startswith('QA-ART '):
                _,stamp,*things=line.split()
                for item in things:
                    kind,key,*box=item.split(',')
                    icons[int(stamp)].append((kind,key,*map(float,box)))
    report=dict(stages=stages,targets=targets,rows=[])
    for start,end,prev,name in intervals:
        focus=[f for f in frames if start<=f['t']<end]
        def summary(key):
            values=[f[key] for f in focus]
            return dict(median=round(statistics.median(values),3) if values else 0,max=max(values,default=0))
        art=defaultdict(set)
        for f in focus:
            for kind,key,x,y,w,h in icons[f['t']]:
                for label,row in targets.items():
                    a,b,c,d=row['box']
                    if a<=x+w/2<a+c and b<=y+h/2<b+d:
                        art[(label,kind)].add(key)
        info=dict(src=prev,dst=name,frames=len(focus),whole=sum(f['whole'] for f in focus),used=sum(bool(f['calls']) for f in focus),
                  last_ms=round((focus[-1]['t']-start)/1000,1) if focus else 0,
                  unique_ids={str(k):len(v) for k,v in art.items()},
                  **{k:summary(k) for k in ['calls','current','previous','shown','painted','images','paths','text']})
        report['rows'].append(dict(info,detail=focus))
        print(f"{prev:>15} -> {name:<15} frames {len(focus):3d}, with paints {info['used']:3d}, last {info['last_ms']:6.1f} ms",
              'median % current/overlay/masked call bounds',*[info[k]['median'] for k in ['current','shown','painted']],
              'max calls',info['calls']['max'],'changed IDs',{k:n for k,n in info['unique_ids'].items() if n>1})
    (root/'menu-report.json').write_text(json.dumps(report,indent=2))
    print('stage state',stages[:6])
    if not stages or 'a11y=false' not in stages[-1] or not frames:
        raise SystemExit('Missing redraws or assistive technology still active')
    assert any(f['calls'] for f in frames), "No observed CPU paint calls"

if __name__=='__main__':analyze(Path(sys.argv[1]))
