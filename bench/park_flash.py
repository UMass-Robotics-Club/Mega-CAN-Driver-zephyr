#!/usr/bin/env python3
"""park_flash.py -- kept so older notes still work. It is now just:  python flash.py --regs <image.hex>

History: this started on 2026-11-17 as the one-session "read registers, then flash" script used right
after bench\\coldplug.py parked the chip. Its erase-by-4-KiB-block + read-back-verify logic (the fix for
the flash-corruption bug) now lives in flash.py, so there is one flashing tool to maintain.
"""
import os
import subprocess
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
args = [a for a in sys.argv[1:] if a not in ("sector", "chip")]   # old 2nd arg is gone: chip erase cannot run on Windows
sys.exit(subprocess.call([sys.executable, os.path.join(root, "flash.py"), "--regs", *args]))
