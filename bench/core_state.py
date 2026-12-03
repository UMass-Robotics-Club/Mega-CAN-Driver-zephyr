"""Read-only: is the core running or halted? Samples PC, and the SysTick counter twice."""
import sys, time
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": False}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    print("state:", t.get_state())
    for i in range(3):
        print(f"  DHCSR 0x{t.read32(0xE000EDF0):08x}  SYST_CVR {t.read32(0xE000E018):08x}  ETH RSR 0x{t.read32(0x45071020):08x} NCR 0x{t.read32(0x45071000):08x} FR {t.read32(0x45071158)}")
        time.sleep(0.3)
