from pathlib import Path
import collections, os, shutil, subprocess as sp, sys, tempfile
from unittest.mock import patch
src=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(src/'tools/package-app'))
import package
host=src/'packages/TelegramHost'
app=package.App(host)
build=package.load(app.script)
arch,folders=package.swift_target()
assert arch==sys.argv[1]
folders=[*folders,*(f for f in os.get_exec_path() if f)]
runtime=package.matching(folders,'swiftCore.dll',arch).parent
vc=package.visual_cpp_folders(arch)
print('target',arch,'runtime mix',collections.Counter(package.executable(t)[0] for t in runtime.glob('*.dll')),flush=True)
for path in [runtime,*vc]:
    for dll in ['vcruntime140.dll','vcruntime140_1.dll','msvcp140.dll']:
        if (path/dll).is_file():
            print(path.name,dll,package.executable(path/dll)[0],flush=True)
with tempfile.TemporaryDirectory(dir='C:/') as scratch:
    root=Path(scratch)
    direct=root/'direct'
    packaged=root/'package'
    for d in [direct,packaged]:d.mkdir()
    program=root/'demo.swift'
    program.write_text('import Foundation\nprint("NATIVE-OK", ProcessInfo.processInfo.processorCount)\n')
    sp.run(['swiftc','-O',str(program),'-o',str(root/'demo.exe')],cwd=root,check=True)
    shutil.copy2(root/'demo.exe',packaged)
    build.copy_swift_runtime(direct)
    assert (direct/'swiftCore.dll').exists()
    assert {package.executable(t)[0] for t in direct.glob('*.dll')}=={arch}
    with patch.object(package,'load',return_value=build), patch.object(build,'bash'),patch.object(build,'build_ffmpeg'),patch.object(build,'build_helper'):
        app.copy_helper_files(packaged)
    assert not list(packaged.glob('*.dll'))
    package.collect_runtime(packaged,arch,folders,vc,package.system_folder())
    for d in [direct,packaged]:
        shutil.copy2(root/'demo.exe',d)
        assert {package.executable(t)[0] for t in d.glob('*.dll')}=={arch}
        result=sp.check_output([str(d/'demo.exe')],cwd=d,env=os.environ|{'PATH':os.pathsep.join(map(str,[package.system_folder(),package.system_folder().parent]))},text=True)
        assert result.startswith('NATIVE-OK')
        print(arch,d.name,len(list(d.glob('*.dll'))),'DLLs',result.strip(),flush=True)

