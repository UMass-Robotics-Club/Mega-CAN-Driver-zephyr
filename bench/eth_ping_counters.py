"""Read-only counters around a laptop ping: do ARP requests arrive, do replies go out?
The GEM statistics registers CLEAR ON READ, so: read once to clear, ping, read again."""
import subprocess, sys, time
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash
R = {"FR (rx frames)": 0x45071158, "BCFR (rx broadcast)": 0x4507115c, "MFR (rx multicast)": 0x45071160,
     "ORLO (rx octets)": 0x45071150, "FT (tx frames)": 0x45071108, "OTLO (tx octets)": 0x45071100,
     "TBFR127 (tx 65-127B)": 0x4507116c, "TBFR64 (tx 64B)": 0x45071118,
     "RSR": 0x45071020, "ISR": 0x45071024, "NCR": 0x45071000}
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    def dump(tag):
        print(f"--- {tag}")
        for n, a in R.items():
            v = t.read32(a)
            if v or n in ("RSR", "ISR", "NCR"): print(f"  {n:<22} 0x{v:x} ({v})")
    dump("cleared (before ping)")
    p = subprocess.run(["ping", "-n", "4", "192.168.10.2"], capture_output=True, text=True)
    print([l for l in p.stdout.splitlines() if "Reply" in l or "Lost" in l or "timed" in l][:6])
    time.sleep(0.3)
    dump("after 4 pings")
