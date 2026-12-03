"""Sample where the CPU is: halt, read PC/LR/xPSR, resume, a few times. Then map with addr2line."""
import sys, time
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    for i in range(5):
        t.halt()
        pc, lr, xpsr, sp = (t.read_core_register(n) for n in ("pc", "lr", "xpsr", "sp"))
        print(f"PC 0x{pc:08x}  LR 0x{lr:08x}  xPSR 0x{xpsr:08x} (IPSR {xpsr & 0x1ff})  SP 0x{sp:08x}")
        t.resume()
        time.sleep(0.2)
