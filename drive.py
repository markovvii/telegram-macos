import json, os, subprocess as sp
from pathlib import Path
w=Path(os.environ['RUNNER_TEMP'])/'driver'
def check(screen,label='initial',args=()):
    proc=sp.run(['tools/loom/loom','drive',screen,*args,'--json'],capture_output=True,timeout=85)
    (w/(screen+'-'+label+'.json')).write_bytes(proc.stdout)
    (w/(screen+'-'+label+'.log')).write_bytes(proc.stderr)
    print(screen,label,proc.returncode,proc.stdout[:125],proc.stderr[-246:],flush=True)
    return proc.returncode
errors=[check('chat.history.list.drawn'),check('chat.history.list.drawn','widget',('--case','widget','--steps','[{"menu":"widget.1"}]')),check('chatlist.list'),check('settings.shortcuts'),check('settings.shortcuts','search',('--steps','[{"press":"search_in_chat"}]'))]
print('exit codes:',errors)
assert not any(errors)
