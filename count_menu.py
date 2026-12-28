"""Aggregate independent paint bounds, current damage and the visible overlay."""
import json, sys, statistics
from pathlib import Path
from collections import defaultdict, Counter
from warm import ROUTE, TARGETS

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
    if len(data[10])!=1: raise ValueError("invalid QA-DRAW viewport")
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

def transitions(events,errors):
    rows=[]
    since=None
    pending=None
    prior='start'
    for e in events:
        if e['event']=='settled':
            since=e['at']
        if e['event']=='move':
            if pending or since is None or e['index']!=len(rows)-(1 if rows else 0):
                errors.append('unordered input')
            pending=e
            if not rows and since is not None:
                rows.append((since,e['at'],'at rest',''))
        if e['event']=='stop':
            if pending is None or pending['index']!=e['index']:
                errors.append('mismatched stop')
                continue
            rows.append((pending['at'],e['at'],prior,pending['name']))
            prior=pending['name']
            pending=None
    if pending or tuple(r[3] for r in rows[1:])!=ROUTE:
        errors.append('incomplete transition route')
    return rows

def analyze(root):
    events=[json.loads(line) for line in (root/'events.jsonl').read_text().splitlines()]
    targets=next((e['labels'] for e in events if e['event']=='targets'),{})
    errors=[e['reason'] for e in events if e['event']=='failure']
    counts=Counter(e['event'] for e in events)
    missing=[k for k in TARGETS if k not in targets]
    if missing:
        errors.append('missing channel actions: '+', '.join(missing))
    if counts['complete']!=1 or counts['visual']!=len(ROUTE)+2:
        errors.append('missing visual checks or completion')
    if any(not e['ok'] for e in events if e['event']=='visual'):
        errors.append('unconfirmed window change')
    for mode in ('plain','calibration'):
        opened=next((e for e in events if e['event']=='open-menu' and e['mode'].startswith(mode)),None)
        if opened is None or not any(e['event']=='warm' and e['log']==opened['mode']+'.txt'
                                     and e['at']<opened['at'] and e['failed']==0 for e in events):
            errors.append('missing warm-up before '+mode)
    intervals=transitions(events,errors)
    stages=[]
    frames=[]
    icons=defaultdict(list)
    log=root/'plain.txt'
    if log.is_file():
        with log.open(errors='replace') as f:
            for line in f:
                if line.startswith('QA-STAGE '):
                    stages.append(line.strip())
                if line.startswith('QA-DRAW '):
                    stamp=int(line.split(' ',2)[1])
                    if intervals and intervals[0][0]<=stamp<intervals[-1][1]:
                        frames.append(parsed(line))
                if line.startswith('QA-ART '):
                    _,stamp,*things=line.split()
                    for item in things:
                        kind,key,*box=item.split(',')
                        icons[int(stamp)].append((kind,key,*map(float,box)))
    if not stages or any(not v.endswith('a11y=false') for v in stages):
        errors.append('no verified accessibility-free stage')
    if not any(f['calls'] for f in frames):
        errors.append('no recorded paint calls')
    if not any(f['t'] in icons for f in frames):
        errors.append('no recorded small image or path IDs')
    report=dict(case=next((e['case'] for e in events if e['event']=='bundle'),None),
                stages=stages,targets=targets,events=counts,errors=errors,missing=missing,
                warm=[e for e in events if e['event']=='warm'],
                readings='Per-frame percentages of the viewport, clipped union. Painted = CPU shape bounds, shown = damage overlay. Image IDs are per process, limited to 64x64.',
                rows=[])
    for start,end,prev,name in intervals:
        focus=[f for f in frames if start<=f['t']<end]
        def summary(key):
            values=[f[key] for f in focus]
            return dict(median=round(statistics.median(values),3) if values else 0,max=max(values,default=0),
                        total=round(sum(values),4))
        art=defaultdict(set)
        left=defaultdict(set)
        sizes=defaultdict(set)
        for f in focus:
            for kind,key,x,y,w,h in icons[f['t']]:
                for label,row in targets.items():
                    a,b,c,d=row['box']
                    if a<=x+w/2<a+c and b<=y+h/2<b+d:
                        art[(label,kind)].add(key)
                        if kind=='4' and x+w/2<a+49:
                            left[label].add(key)
                            sizes[label].add((w,h))
        info=dict(src=prev,dst=name,duration_ms=round((end-start)/1000,1),frames=len(focus),
                  whole=sum(f['whole'] for f in focus),used=sum(bool(f['calls']) for f in focus),
                  last_ms=round((focus[-1]['t']-start)/1000,1) if focus else 0,
                  unique_ids={str(k):len(v) for k,v in art.items()},
                  image_ids={k:len(art[k,'4']) for k in targets},
                  path_ids={k:len(art[k,'2']) for k in targets},
                  left_image_ids={k:len(left[k]) for k in targets},
                  left_image_sizes={k:sorted(v) for k,v in sizes.items()},
                  **{k:summary(k) for k in ['calls','current','previous','shown','painted','images','paths','text']})
        if name and prev!=name and not info['used']:
            errors.append('no observed paint on '+prev+' -> '+name)
        report['rows'].append(dict(info,detail=focus))
        print(f"{prev:>15} -> {name:<15} frames {len(focus):3d}, paints {info['used']:3d}, whole {info['whole']:3d}",
              'median % current/overlay/CPU',*[info[k]['median'] for k in ('current','shown','painted')],
              'left image IDs',{k:n for k,n in info['left_image_ids'].items() if n})
    print('events',dict(counts),'errors',errors)
    (root/'menu-report.json').write_text(json.dumps(report,indent=2))
    return report

if __name__=='__main__':
    sys.exit(bool(analyze(Path(sys.argv[1]))['errors']))
