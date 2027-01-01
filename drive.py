from pathlib import Path
import json,subprocess as sp,sys,hashlib
out=Path(sys.argv[1])
target=Path("packages/FeatureScreensUI/Sources/FeatureScreensUI/Loom")
docs=['channel.wallpapers','wallpaper.picker','wallpaper.preview']
rows=[(n,None,None) for n in docs]
for doc in docs:
 cfg=json.loads((target/(doc+'.mock.json')).read_bytes())
 rows += [(doc,k,None) for k in cfg.get('scenarios',{})]
rows+= [('channel.wallpapers',None,k) for k in ('choose','theme-A')]
rows+= [('wallpaper.preview',m,k) for m,k in [('photo','toggle-blur'),('photo','apply'),('photo','dismiss'),('two','share'),('one','share'),('photo','share'),('pattern','toggle-pattern'),('color','toggle-color'),('two','rotate-colors')]]
errors=[]
for look in ['day','night']:
 for doc,mock,press in rows:
  args=['bash','tools/loom/loom','drive',doc,'--'+look,'--json','--frames','--size','420x740']
  if mock:args+=['--case',mock]
  if press:args+=['--steps',json.dumps([{'press':press}])]
  key='-'.join([doc,look,mock or 'normal',press or 'view'])
  p=sp.run(args,timeout=140,capture_output=True)
  (out/(key+'.json')).write_bytes(p.stdout)
  if press=='share' and mock=='photo':
   if p.returncode!=0 and '"share" is no such element' in p.stderr.decode(errors='replace'):
    print('OK',key,'hidden for local photo')
   else: errors.append(key)
   continue
  try:
   obj=json.loads(p.stdout)
   steps=obj.get('steps') or []
   if p.returncode!=0 or press and (not steps or steps[0].get('action')!='press'):raise ValueError('action')
   if press=='share' and 'ui.share' not in str(steps[0].get('effects')):raise ValueError('missing ui.share')
   print('OK',key,len(p.stdout),hashlib.sha256(p.stdout).hexdigest()[:14], str(steps[0].get('effects') or [])[:140] if press else '')
  except Exception as e:
   errors.append(key)
   print('FAILED',key,str(e),p.stderr.decode(errors='replace')[-186:])
print(len(rows)*2,'cases, failed',len(errors),errors)
if errors: sys.exit(1)