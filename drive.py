import json, os, subprocess as sp
from pathlib import Path
w=Path(os.environ['RUNNER_TEMP'])/'driver'
s=json.loads(Path('packages/FeatureScreensUI/Sources/FeatureScreensUI/Loom/share.modal.mock.json').read_text())['state']
def check(label,args):
    proc=sp.run(['tools/loom/loom','drive','share.modal',*args,'--json'],capture_output=True,timeout=75)
    (w/(label+'.json')).write_bytes(proc.stdout)
    (w/(label+'.log')).write_bytes(proc.stderr)
    print(label,proc.returncode,proc.stdout[:320],proc.stderr[:200],flush=True)
    return proc.returncode
errors=[check('initial',[])]
for multi in (False,True):
    for name,query,steps in [('fresh','Alice',[{'key':'return'}]), ('old','Bob',[{'key':'return'}]), ('click','Alice',[{'press':'peer:300'}])]:
        state={'isForward':True,'multipleSelection':multi,'items':{**s['items'],'rows':[s['items']['rows'][2]],'query':'Alice'}}
        prefix=[{'focus':'search'},{'type':['search',query]}]
        errors.append(check(name+('-multi' if multi else '-one'),['--state',json.dumps(state),'--steps',json.dumps(prefix+steps)]))
print('exit codes:',errors)
assert errors[0]==0 and 0 in errors[1:]
