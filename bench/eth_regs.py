"""Read-only: ETH wrapper, GCLK and PLL1 registers on a RUNNING chip (attach, no halt, no writes).

Used 2026-12-01 to see why the ETH wrapper SWRST timed out ("ETH SWRST did not complete").
Run with D attached AFTER the app booted (golden rule 1).
"""
import sys
from pathlib import Path

from pyocd.core.helpers import ConnectHelper

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash  # TARGET, PACK

REGS = [
    ("ETH_CTRLA", 0x45070000), ("ETH_CTRLB", 0x45070004), ("ETH_SYNCB", 0x45070020),
    ("ETH_NCR", 0x45071000), ("ETH_NCFGR", 0x45071004), ("ETH_NSR", 0x45071008),
    ("GCLK_SYNCBUSY", 0x44050004),
    ("GCLK_GENCTRL[0]", 0x44050020), ("GCLK_GENCTRL[3]", 0x44050020 + 4 * 3),
    ("GCLK_PCHCTRL[54] GMAC_TX", 0x44050080 + 4 * 54),
    ("OSCCTRL_STATUS", 0x44040010),
]
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
if s is None:
    sys.exit("no probe")
with s:
    t = s.target
    for name, addr in REGS:
        try:
            print(f"{name:<28} 0x{addr:08x} = 0x{t.read32(addr):08x}")
        except Exception as e:
            print(f"{name:<28} 0x{addr:08x}   READ FAILED: {str(e)[:70]}")
