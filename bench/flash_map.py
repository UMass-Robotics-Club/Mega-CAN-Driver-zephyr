#!/usr/bin/env python3
"""flash_map.py -- READ-ONLY: compare the flash against a hex, per 1 KiB row, read twice.

Usage: python bench\\flash_map.py path\\to\\image.hex
Needs the chip reachable (parked via bench\\coldplug.py, or still halted from park_flash.py).
"""
import sys

from intelhex import IntelHex
from pyocd.core.helpers import ConnectHelper

TARGET = "pic32cz8110ca80208"
PACK = "Microchip.PIC32CZ-CA80_DFP.1.7.219.pack"
ROW = 1024

ih = IntelHex(sys.argv[1])
lo, hi = ih.segments()[0]
want = bytes(ih[a] for a in range(lo, hi))
opts = {"target_override": TARGET, "pack": PACK, "frequency": 2000000,
        "connect_mode": "halt", "resume_on_disconnect": False}
session = ConnectHelper.session_with_chosen_probe(options=opts)
if session is None:
    sys.exit("no debug probe found")
with session:
    t = session.board.target
    print("state:", t.get_state())
    a = bytes(t.read_memory_block8(lo, hi - lo))
    b = bytes(t.read_memory_block8(lo, hi - lo))
    print(f"two reads identical: {a == b}")
    print("row  addr        match%   first 8 bytes read | want")
    for off in range(0, hi - lo, ROW):
        w, g = want[off:off + ROW], a[off:off + ROW]
        same = sum(1 for x, y in zip(w, g) if x == y)
        flag = "" if same == len(w) else "  <-- differs"
        print(f"{off // ROW:3d}  {lo + off:#010x}  {100 * same // len(w):3d}%   {g[:8].hex()} | {w[:8].hex()}{flag}")
    tail = bytes(t.read_memory_block8(hi + 0x100, 16))
    print(f"just past the image @{hi + 0x100:#010x}: {tail.hex()} (0xff.. = erased)")
