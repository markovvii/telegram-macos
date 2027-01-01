from pathlib import Path
import subprocess as sp,json,sys
side=sys.argv[1]
folder=Path('../test')/side
folder.mkdir(parents=True,exist_ok=True)
cases=[
 ('default','qr.studio',None,None),
 ('failed','qr.studio','refused',None),
 ('closed','qr.studio','closed',None),
 ('light','qr.studio','light',None),
 ('colors','qr.studio','colors',None),
 ('dark','qr.studio','colorsDark',None),
 ('gifts','qr.studio','gifts',None),
 ('settings','settings.root',None,'account-qr-code'),
 ('card','qr.studio','coded',None),
 ('color','qr.studio',None,'tab-color'),
 ('emoji','qr.studio',None,'tab-emoji'),
 ('gift','qr.studio',None,'tab-gift'),
 ('empty','qr.studio','noGifts',None),
 ('readonly','qr.studio','plain',None),
 ('toast','qr.studio','toast',None),
 ('share','qr.studio','coded','share')
]
errors=[]
[studio]=Path('packages').glob('*/Sources/*/Loom/qr.studio.loom')
source=studio.read_text().splitlines()
fixture=studio.with_suffix('.mock.json')
if side=='after': (folder.parent/'current.json').write_bytes(fixture.read_bytes())
else:
    current=json.loads((folder.parent/'current.json').read_text())
    old=json.loads(fixture.read_text())
    old['scenarios']['coded']=current['scenarios']['coded']
    assert old==current
    fixture.write_bytes((folder.parent/'current.json').read_bytes())
for look in ['day','night']:
    for label,doc,case,press in cases:
        args=['bash','tools/loom/loom','drive',doc,'--'+look,'--json','--frames','--size','420x740']
        if case: args+=['--case',case]
        if press: args+=['--steps',json.dumps([{'press':press}])]
        name=look+'-'+label
        done=sp.run(args,capture_output=True,timeout=100)
        (folder/(name+'.json')).write_bytes(done.stdout)
        print(side,name,'result',done.returncode,len(done.stdout))
        if done.returncode!=0:
            errors.append(name)
            print(done.stderr[-520:].decode(errors='replace'),done.stdout[-365:].decode(errors='replace'))
        else:
            data=json.loads(done.stdout)
            assert isinstance(data,dict)
            if press:
                assert data['steps'] and data['steps'][0]['action']=='press' and data['steps'][0]['effects'],data
                if label=='settings':assert 'settingsRoot.open' in str(data['steps'])
                if label=='share':assert 'ui.menu' in str(data['steps'])
            for item in data.get('findings',[]):
                site=item.get('source','')
                if 'qr.studio.loom:' in site:
                    path,line,col=site.rsplit(':',2)
                    assert Path(path).resolve()==studio.resolve()
                    item['source']=[source[int(line)-1],col]
            dest=folder/(name+'.same.json')
            dest.write_text(json.dumps(data,sort_keys=True))
            if side=='before' and dest.read_bytes()!=(folder.parent/'after'/dest.name).read_bytes():
                print(name,'difference to review')
                errors.append('diff '+name)
(folder/'errors.json').write_text(json.dumps(errors))

