"""Experiment (2026-12-01): does enabling GCLK channel 55 (GMAC_TSU) let the stuck ETH wrapper
SWRST finish? Attach to the RUNNING chip, read, write PCHCTRL[55], read again. Undone by a reset."""
import sys, time
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash

PCH55 = 0x44050080 + 4 * 55
CTRLA, SYNCB = 0x45070000, 0x45070020
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    show = lambda tag: print(f"{tag:<26} PCHCTRL[55]=0x{t.read32(PCH55):08x} CTRLA=0x{t.read32(CTRLA):08x} SYNCB=0x{t.read32(SYNCB):08x}")
    show("before")
    t.write32(PCH55, 0x43)      # CHEN=1, GEN=3 (125 MHz)
    time.sleep(0.05)
    show("after enable (gen3)")
