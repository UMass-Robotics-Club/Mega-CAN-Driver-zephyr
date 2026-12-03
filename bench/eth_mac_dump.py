"""Read-only: dump every non-zero ETH/GEM register (with SVD names) from the RUNNING chip.
Shows whether the MAC is enabled and whether frames were sent/received (counters)."""
import sys, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash

root = ET.fromstring(zipfile.ZipFile(flash.PACK).read("CA80/svd/PIC32CZ8110CA80208.svd"))
regs = {}
for p in root.iter("peripheral"):
    if p.findtext("name") == "ETH":
        base = int(p.findtext("baseAddress"), 0)
        for r in p.iter("register"):
            regs[base + int(r.findtext("addressOffset"), 0)] = r.findtext("name")
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    for addr in sorted(a for a in regs if 0x45070000 <= a <= 0x45071200):
        try:
            v = t.read32(addr)
        except Exception as e:
            print(f"{regs[addr]:<14} 0x{addr:08x} READ FAILED"); continue
        if v or regs[addr] in ("NCR", "NCFGR", "NSR", "RSR", "TSR", "ISR"):
            print(f"{regs[addr]:<14} 0x{addr:08x} = 0x{v:08x}")
