#!/usr/bin/env python3
"""Apply upstream ce2aebe68275f81123b18b8f0f739ef35ccd07bb to the disposable checkout and verify each restored blob."""
from pathlib import Path
import hashlib,os,subprocess as sp,sys

HERE = Path(__file__).resolve().parent
RECORDS = """b5981f966cc1bffac9806be71c50f201cfba3aa4	packages/PlatformServices/Sources/PlatformLinux/DesktopNotificationError.swift
a11a6fda93e6c4e376e43685986412e67341683a	packages/PlatformServices/Sources/PlatformLinux/PortalAccessibility.swift
9d1d383842ddf091c2f5fd8ba3431de020502093	packages/PlatformServices/Sources/PlatformLinux/PortalRGB.swift
efb79b541450629449c5909cd4f4e2ce4c1f150d	packages/PlatformServices/Sources/PlatformWindows/WindowsFeedback.swift
de3a40d95b7ae3cd7fc81541e70d9c73447f9541	packages/PlatformServices/Sources/PlatformWindows/WindowsWorkspace.swift
"""
PATCH = HERE/"Restore9756.patch"
EXPECTED = "cad53a74d6bfea4fcc875783ed4d1565217b7eb71989cc8af6ced72079631950"


def apply(root):
    assert hashlib.sha256(PATCH.read_bytes()).hexdigest() == EXPECTED
    env = dict(os.environ,GIT_NO_LAZY_FETCH="1",GIT_CEILING_DIRECTORIES=str(root.parent.resolve()))
    for cmd in (["git","apply","--check","--whitespace=error",str(PATCH)],["git","apply","--whitespace=error",str(PATCH)]):
        sp.run(cmd,cwd=root,check=True,env=env)
    for record in RECORDS.splitlines():
        expected, file = record.split()
        actual = sp.check_output(["git","hash-object","--no-filters",file],cwd=root,env=env).decode().strip()
        assert actual == expected, (file,actual,expected)
        print("Restored",expected,file)


if __name__=="__main__":
    assert os.environ.get("GITHUB_REPOSITORY")=="markovvii/telegram-macos"
    assert Path.cwd().resolve() == Path(os.environ["GITHUB_WORKSPACE"]).resolve()/"app"
    apply(Path.cwd())
