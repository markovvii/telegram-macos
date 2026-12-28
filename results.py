import json,sys
from pathlib import Path
source,phase=sys.argv[1:]
data=json.loads(Path(source).read_text())
failed=[t for t in data['tests'] if t.get('error')]
print(phase,data['passed'],'passed',data['failed'],'failed',[(t['name'],t['error'][:190]) for t in failed][:6])
assert len(data['tests'])>=21
if phase=='before':
 assert data['failed']==len(failed)==1
 assert 'Clearing and retyping' in failed[0]['name'] and 'navigate.pushChat' in failed[0]['error']
else:
 assert data['failed']==len(failed)==0
