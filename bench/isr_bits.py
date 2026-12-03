"""Sample GEM ISR (clear on read) 300 times; show which bits keep re-asserting (interrupt storm source)."""
import sys, time, collections
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 2000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    c = collections.Counter()
    t0 = time.time()
    for _ in range(300):
        c[t.read32(0x45071024)] += 1
    dt = time.time() - t0
    print(f"300 reads in {dt:.2f}s")
    for v, n in c.most_common(8): print(f"  ISR 0x{v:08x}  x{n}")
    print(f"IRQ202 active={(t.read32(0xE000E300 + 4*6) >> 10) & 1} pending={(t.read32(0xE000E200 + 4*6) >> 10) & 1}")
