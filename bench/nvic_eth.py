"""Read-only: NVIC state of IRQ 202 (ETH queue 0): enabled / pending / active / priority, plus the MAC's mask."""
import sys
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash
IRQ = 202
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    w, b = IRQ // 32, IRQ % 32
    rd = lambda base: (t.read32(base + 4 * w) >> b) & 1
    print(f"IRQ {IRQ}: enabled={rd(0xE000E100)} pending={rd(0xE000E200)} active={rd(0xE000E300)}")
    print(f"priority byte = 0x{t.read8(0xE000E400 + IRQ):02x}")
    print(f"MAC IMR (1=masked) = 0x{t.read32(0x45071030):08x}   NCR = 0x{t.read32(0x45071000):08x}")
    print(f"PRIMASK/BASEPRI via DHCSR state only: DHCSR=0x{t.read32(0xE000EDF0):08x}")
