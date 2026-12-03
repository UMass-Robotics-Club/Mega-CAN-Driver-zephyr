#!/usr/bin/env python3
r"""
erase_test.py -- DIAGNOSTIC (WRITES: erases ONE 4 KiB flash block at 0x08001000). Needs the chip parked.

Proves what the flash controller really erases and shows pyOCD's flash geometry. This is the test that
found the flash-erase bug (2026-11-17): pyOCD says the boot flash is one 0x20000-byte sector, the chip
erases 0x1000 per command (0x1000-0x1FFF went to 0xFF, 0x2000 untouched).
Run:  python bench\coldplug.py  (park),  then  python bench\erase_test.py
"""
import sys
from pyocd.core.helpers import ConnectHelper
from pyocd.flash.flash import Flash
opts={"target_override":"pic32cz8110ca80208","pack":"Microchip.PIC32CZ-CA80_DFP.1.7.219.pack","frequency":2000000,"connect_mode":"halt","resume_on_disconnect":False}
s=ConnectHelper.session_with_chosen_probe(options=opts)
FCW_STATUS=0x44002018
with s:
    t=s.board.target
    for r in t.memory_map:
        if r.is_flash: print("flash region:",hex(r.start),"len",hex(r.length),"sector",hex(r.sector_size),"page",hex(r.page_size),"erased=",hex(r.erased_byte_value))
    reg=t.memory_map.get_region_for_address(0x08001000)
    print("region for 0x08001000:",reg.name, "sector_size",hex(reg.sector_size))
    print("FCW_STATUS before:",hex(t.read32(FCW_STATUS)))
    print("before @0x08001000:",bytes(t.read_memory_block8(0x08001000,16)).hex())
    f=reg.flash
    f.init(f.Operation.ERASE)
    try:
        f.erase_sector(0x08001000)
        print("erase_sector returned OK")
    except Exception as e: print("erase_sector EXC:",type(e).__name__,str(e)[:100])
    print("FCW_STATUS after erase:",hex(t.read32(FCW_STATUS)))
    f.uninit()
    for off in (0,0x400,0x800,0xC00,0x1000,0x2000):
        print(f"after erase @{0x08001000+off:#010x}:",bytes(t.read_memory_block8(0x08001000+off,16)).hex())
