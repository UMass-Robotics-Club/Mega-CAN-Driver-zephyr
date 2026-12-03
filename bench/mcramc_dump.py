"""Read-only: dump the MCRAMC (SRAM ECC controller) registers from the RUNNING chip.
A double-bit ECC error makes MCRAMC answer a bus master with an error (HRESP), and it logs the
failing address and host here."""
import sys, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from pyocd.core.helpers import ConnectHelper
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash
root = ET.fromstring(zipfile.ZipFile(flash.PACK).read("CA80/svd/PIC32CZ8110CA80208.svd"))
regs = []
for p in root.iter("peripheral"):
    if p.findtext("name") == "MCRAMC":
        base = int(p.findtext("baseAddress"), 0)
        for r in p.iter("register"):
            regs.append((base + int(r.findtext("addressOffset"), 0), r.findtext("name")))
opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
with s:
    t = s.target
    for addr, name in sorted(regs):
        try:
            print(f"{name:<14} 0x{addr:08x} = 0x{t.read32(addr):08x}")
        except Exception as e:
            print(f"{name:<14} 0x{addr:08x} READ FAILED")
