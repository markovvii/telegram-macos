from pathlib import Path
import subprocess as sp,json,sys
side=sys.argv[1]
folder=Path('../test')/side
folder.mkdir(parents=True,exist_ok=True)
cases=[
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
            assert isinstance(json.loads(done.stdout), (list,dict))
(folder/'errors.json').write_text(json.dumps(errors))

