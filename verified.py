import os,json,sys,hashlib,subprocess,shutil
from collections import Counter
from pathlib import Path
w=Path(sys.argv[1])
def icon(f,box):
    image=(['convert',str(f),'-depth','8','rgb:-'] if shutil.which('convert') else
           ['ffmpeg','-v','error','-i',str(f),'-pix_fmt','rgb24','-f','rawvideo','-'])
    buf=subprocess.check_output(image,timeout=10)
    assert len(buf)==3*1160*800
    x,y,width,height=box
    cells={(i,j):tuple(buf[p:p+3]) for j in range(3,height-3) for i in range(5,42)
            if (p:=3*((y+j)*1160+x+i))}
    bg=Counter(cells.values()).most_common(1)[0][0]
    ink={k for k,c in cells.items() if max(abs(x-y) for x,y in zip(c,bg))>66}
    assert len(ink)>55 and len(ink)<160, (f,len(ink))
    bounds=[(min(q),max(q)) for q in zip(*ink)]
    assert bounds==[(19,35),(8,25)],bounds
    raw=bytes(v for color in cells.values() for v in color)
    print(f.name,"pixels",len(ink),"bounds",bounds,"RGB",hashlib.sha256(raw).hexdigest())
    return raw
rows={}
key='select chats'
for side in ('before','after'):
    report=json.loads((w/side/'menu-report.json').read_text())
    assert not report['errors'] and not report['missing']
    rows[side]=report['rows']
    assert len(rows[side])==11
    selected=[(i,r) for i,r in enumerate(rows[side]) if r['dst']==key]
    assert len(selected)==2
    print(side,'select',[(i,r['frames'],r['whole'],r['left_image_ids'][key],r['path_ids'][key],r['calls']['total'],r['painted']['total']) for i,r in selected])
    pixels=[]
    for i,r in selected:
        assert r['used']>0
        if side=='before':
            assert r['left_image_ids'][key]>5
        else:
            assert r['left_image_ids'][key]==0 and r['path_ids'][key]<=2
            pixels.append(icon(w/side/f'plain-{i-1}.png',report['targets'][key]['box']))
    if side=='after':
        # A retained menu may reuse the vector before both entries. Verify every
        # pixel against a capture that actually redrew the corresponding path.
        expected = {
            "day": "e2b2831d44ed518c4b1556e97bc67e6d0592d1952dc8964e0a1bb961d5956811",
            "night": "21621e2eb182c7da4ef17d82fdeb8f8f0d047a15e523448511df53b611a23a5c",
        }
        assert hashlib.sha256(pixels[0]).hexdigest() == expected[os.environ["THEME"]]
        assert pixels[0]==pixels[1], 'The visible icon changed between visits'
assert json.loads((w/'before/menu-report.json').read_text())['targets']==json.loads((w/'after/menu-report.json').read_text())['targets']
for a,b in zip(rows['before'],rows['after']):
    assert (a['src'],a['dst'])==(b['src'],b['dst'])
    if a['dst']==key:
        assert b['calls']['total']<a['calls']['total'] and b['painted']['total']<a['painted']['total']
        assert b['frames'] < a['frames'] and b['whole'] <= a['whole']
