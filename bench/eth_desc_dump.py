"""Read-only: dump the GEM RX/TX descriptor rings from the RUNNING chip."""
import sys
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    for name, reg in (("RX", 0x45071018), ("TX", 0x4507101c)):
        base = t.read32(reg)
        print(f"{name} ring base 0x{base:08x}")
        for i in range(8):
            a, st = t.read32(base + 8 * i), t.read32(base + 8 * i + 4)
            print(f"  [{i}] addr/flags=0x{a:08x} status=0x{st:08x}")
    print("RSR 0x%08x  ISR(read-clears!) skipped" % t.read32(0x45071020))
