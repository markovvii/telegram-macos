#!/usr/bin/python3
"""Use the PanelVerify CLI with the configured window size for full screenshots.

Keep PanelVerify.py, PanelFocus.py and Capture.py alongside this file.
"""
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import PanelVerify as driver


def install():
    # PanelFocus.picture bound its default to 1160x800 at import. The popover
    # configures 900x640 later, in the Xvfb child. Crops keep their own sizes.
    original = driver.p.picture

    def picture(path, raw, size=None, limit=760):
        actual = driver.cap.SIZE if size is None else size
        driver.check(len(raw) == actual[0]*actual[1]*4, "Unexpected BGRX screenshot size")
        original(path, raw, actual, limit)

    driver.p.picture = picture
    driver.cap.SCRIPT = Path(__file__).resolve()


if __name__ == "__main__":
    os.umask(0o077)
    driver.check(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    driver.cap.offline()
    install()
    if sys.argv[1:2] == ["--one"]:
        driver.one(json.loads(sys.argv[2]))
    else:
        driver.run()
