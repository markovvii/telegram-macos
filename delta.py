from pathlib import Path
import re,sys
folder=Path(sys.argv[1])
def summary(side):
    count=0
    failed=[]
    pages=sorted(folder.glob(side+'-qr.*.log'))
    assert len(pages)==10
    for p in pages:
        s=p.read_text()
        [(good,bad)]=re.findall(r'(\d+) passed, (\d+) failed',s)
        count+=int(good)
        labels=set(re.findall(r'(qr\.[a-z]+\.test\.loom):\d+ (.*?): expectation failed:',s))
        assert len(labels)==int(bad),(p,bad,labels)
        failed+=sorted(labels)
    print(side,count,'passed, failures:',failed)
    return count,failed
a,b=summary('before')
c,d=summary('after')
assert c>=a+8 and b==d
for check in ['skin-branches','skin-coverage','swift-size','deps','linux','portable','loom-check']:
    print(check)
    for side in ['before','after']:
        s=(folder/(side+'-lint-'+check+'.log')).read_text()
        if 'QrStudio' in s or 'qr.studio' in s or 'QrStudioUI' in s:
            print(side,[line[:210] for line in s.splitlines() if 'QrStudio' in line or 'qr.studio' in line][:5])

import json
a,b=[json.loads((folder/(s+'-counts.json')).read_bytes()) for s in ('before','after')]
print('Swift total',a['total'],b['total'])
assert a['total']==918911 and b['total']==918487
