#!/usr/bin/env python3
"""flash_who.py -- READ-ONLY: which known image does the flash content match, row by row?
Usage: python bench\flash_who.py a.hex b.hex ...   (needs the chip reachable)"""
import sys
from intelhex import IntelHex
from pyocd.core.helpers import ConnectHelper
opts = {"target_override": "pic32cz8110ca80208", "pack": "Microchip.PIC32CZ-CA80_DFP.1.7.219.pack",
        "frequency": 2000000, "connect_mode": "halt", "resume_on_disconnect": False}
imgs = {}
for f in sys.argv[1:]:
    ih = IntelHex(f); lo, hi = ih.segments()[0]; imgs[f] = (lo, hi, ih)
top = max(hi for lo, hi, _ in imgs.values())
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.board.target
    got = bytes(t.read_memory_block8(0x08000000, top - 0x08000000))
    for f, (lo, hi, ih) in imgs.items():
        want = bytes(ih[a] for a in range(lo, hi))
        n = min(len(want), len(got))
        rows = []
        for off in range(0, n, 1024):
            w, g = want[off:off + 1024], got[off:off + 1024]
            rows.append(100 * sum(1 for x, y in zip(w, g) if x == y) // len(w))
        print(f"{f}: {hi - lo} B, overall {100 * sum(1 for x, y in zip(want, got) if x == y) // n}% match")
        print("   per-1KiB-row %:", rows)
