from PIL import Image,ImageChops
from pathlib import Path
import json,os,hashlib
style=os.environ['STYLE']
base=Path(os.environ['RUNNER_TEMP'])/'records'
def read(p):return json.loads(p.read_bytes())
def named(o):
    if isinstance(o,list):
        for v in o:yield from named(v)
    elif isinstance(o,dict):
        if o.get('visible',True) and o.get('id'):yield o
        for v in o.values():
            if isinstance(v,(list,dict)):yield from named(v)
def difference(a,b):
    with Image.open(a) as one, Image.open(b) as two:
        assert one.size==two.size==(2320,1600)
        dif=ImageChops.difference(one.convert('RGB'),two.convert('RGB'))
        r,g,b=dif.split()
        mag=ImageChops.lighter(ImageChops.lighter(r,g),b)
        count=lambda v:sum(v.histogram()[1:])
        x=mag.width
        return dict(all=count(mag),box=mag.getbbox(),right=count(mag.crop((600,0,x,mag.height))),
                    above8=sum(mag.histogram()[9:]),max=mag.getextrema()[1])
original=read(base/'comparison.json')
assert original['theme']==style
selections={}
details={}
errors=[]
docs=read(base/'documents.json')
hashes = [{entry['sha256'] for file,entry in docs[s].items() if file.endswith('.loomb')} for s in ('before','after')]
if not all(hashes) or not hashes[0].isdisjoint(hashes[1]):
    errors.append(['Verify the runtime Appearance documents',docs])
for side in ('before','after'):
    root=base/side/style
    run=read(root.parent/'summary.json')['cases'][style]
    assert not run['errors'] and len(run['stages'])>=48
    assert run['stages'][0]['seed']
    frames={}
    stages=[s['name'] for s in run['stages']]
    for name in stages:
        fields={v['id']:v for v in named(read(root/(name+'.json')))}
        def frame(k):return fields[k]['frame'] if k in fields else None
        def value(k):return fields.get(k,{}).get('text')
        frames[name]=dict(row=frame('theme_wallpaper'),quick=value('value:quick_search'),thumb=frame('accent'),
                          default=frame('default'),left=frame('pane:1'),root=frame('wallpaper'))
    for stage,expected in [('30-shortcuts','Ctrl+K'),('32-cancel','Ctrl+K'),('33-bind','Ctrl+Shift+J'),('34-reopen','Ctrl+Shift+J'),('35-reset','Ctrl+K'),('36-recheck','Ctrl+K')]:
        if frames[stage]['quick']!=expected:errors.append([side,stage,"unexpected Quick Search binding"])
    if frames['04-scrolled']['row'][1]>=frames['00-appearance']['row'][1]:
        errors.append([side,"the wallpaper row did not move up"])
    changes={}
    for s,t in [('08-picker','15-after-cancel'),('08-picker','17-reopened'),('17-reopened','19-reopened'),('08-picker','19-reopened'),('08-picker','22-builtin-reopen'),('00-appearance','16-save'),('16-save','18-direct-default')]:
        changes[s+' '+t]=difference(root/(s+'.png'),root/(t+'.png'))
    for k in ['08-picker 17-reopened','17-reopened 19-reopened']:
        if changes[k]['right']==0:errors.append([side,k,"no visible change after applying wallpaper"])
    # Choosing the blank tile is distinct from restoring the initial built-in day wallpaper.
    # Check the blue selection disk and white check mark at each of the three tile positions.
    blue=(36,129,204) if style=='day' else (46,166,255)
    initial=1454 if style=='day' else 990
    selections[side]={}
    for key,want in [('08-picker',initial),('15-after-cancel',initial),('17-reopened',1222),('19-reopened',990),('22-builtin-reopen',1454)]:
        with Image.open(root/(key+'.png')) as pic:
            rgb=pic.convert('RGB')
            marks=[x for x in (990,1222,1454) if all(rgb.getpixel((x+dx,y))==col for dx,y,col in [(-11,667,blue),(11,682,blue),(17,676,blue),(-5,681,(255,255,255)),(0,696,(255,255,255))])]
        print(side,key,'selected',marks,'expected',want)
        selections[side][key]=marks
        if marks!=[want]:errors.append([side,key,'unexpected selection',marks,want])
    other='08-picker 19-reopened' if style=='day' else '08-picker 22-builtin-reopen'
    if changes[other]['right']==0:errors.append([side,other,'expected a different wallpaper'])
    for k in ['08-picker 15-after-cancel',('08-picker 22-builtin-reopen' if style=='day' else '08-picker 19-reopened')]:
        if changes[k]['right']!=0:errors.append([side,k,'check saved state of picker after cancel/reset',changes[k]])
    details[side]=dict(frames=frames,changes=changes,stages=stages)
assert details['before']['stages']==details['after']['stages']
comparisons={}
for name in details['before']['stages']:
    files=[base/side/style/(name+'.png') for side in ('before','after')]
    d=difference(*files)
    d['geometryAndShortcutMatch']=details['before']['frames'][name]==details['after']['frames'][name]
    d['sha256']=[hashlib.sha256(p.read_bytes()).hexdigest() for p in files]
    assert d['sha256']==original['comparisons'][name]['sha256']
    # The first sample chat's local timestamp can change between runs. No other changes allowed.
    if d['box'] not in [None,(477,204,579,222),(518,134,628,154),(548,134,628,154)]:
        errors.append([name,'unexpected pixels',d['box']])
    comparisons[name]=d
    print(name,d['all'],d['right'],d['box'],d['geometryAndShortcutMatch'])
    if not d['geometryAndShortcutMatch']:errors.append([name,'geometry or shortcuts changed'])
assert len(comparisons)==len(original['comparisons'])==51
results=dict(selections=selections,theme=style,comparisons=comparisons,errors=errors,observations=details)
(base/'selection.json').write_text(json.dumps(results,indent=2))
assert not errors,errors