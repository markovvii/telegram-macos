#!/usr/bin/env python3
"""Verify both native input inventories, the shared toolchain, and the five #9756 Swift files independently."""
import hashlib,sys,subprocess as sp
from pathlib import Path

OLD="e85301be86d6142cef501e98b1bdc1f246ec941024a4b19d7528046aa6ebbb58"
NEW="c821429e3bb152f3e86600de268f7c566e923a051ed40e5814e619bd6bde191e"
FILES="""b5981f966cc1bffac9806be71c50f201cfba3aa4	packages/PlatformServices/Sources/PlatformLinux/DesktopNotificationError.swift
a11a6fda93e6c4e376e43685986412e67341683a	packages/PlatformServices/Sources/PlatformLinux/PortalAccessibility.swift
9d1d383842ddf091c2f5fd8ba3431de020502093	packages/PlatformServices/Sources/PlatformLinux/PortalRGB.swift
efb79b541450629449c5909cd4f4e2ce4c1f150d	packages/PlatformServices/Sources/PlatformWindows/WindowsFeedback.swift
de3a40d95b7ae3cd7fc81541e70d9c73447f9541	packages/PlatformServices/Sources/PlatformWindows/WindowsWorkspace.swift"""
BEFORE="5ae253f3a522ef8906611ef4fec3b026a17f2aa0"
AFTER="2beb87e672c7a5db7b03fa03ac58bd6ab5d9821f"


def verify(previous,current):
    native,oldenv=previous.split(b"\npublic ios ",1)
    final,newenv=current.split(b"\npublic ios ",1)
    assert hashlib.sha256(native).hexdigest()==OLD
    assert hashlib.sha256(final).hexdigest()==NEW
    assert oldenv==newenv and oldenv.startswith(b"d5a326079a3a64df6dc82495d5d7dfd6c0441492\n")
    first = b"040000 tree d2daffb18c4416b00967e171a6327f8ae88bdec6\tpackages/PlatformServices"
    last = b"040000 tree 45834ba227207297955187823ce1971817b1cae2\tpackages/PlatformServices"
    assert native.count(first)==final.count(last)==1 and native.replace(first,last)==final


if __name__=="__main__":
    verify(*[Path(name).read_bytes() for name in sys.argv[1:]])
    ref=sp.check_output(["git","-C","app","rev-parse","HEAD"]).decode().strip()
    assert ref in (BEFORE,AFTER)
    for row in FILES.splitlines():
        blob,file=row.split()
        assert sp.check_output(["git","-C","app","hash-object","--no-filters",file]).decode().strip()==blob
        print("Verified",file,blob)
    print("Both native input manifests verified, the only changed tree contains the five restored Swift files")
