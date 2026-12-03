"""Read-only SWD debug-port probe: what does the DP itself say before any memory access?"""
import sys
from pyocd.probe.aggregator import DebugProbeAggregator
from pyocd.probe.debug_probe import DebugProbe

DPIDR, ABORT, CTRLSTAT, SELECT, RDBUFF = 0x0, 0x0, 0x4, 0x8, 0xC


def tryit(label, fn):
    try:
        v = fn()
        print(f"{label}: OK {v if v is None or not isinstance(v, int) else hex(v)}")
        return v
    except Exception as e:  # noqa: BLE001
        print(f"{label}: {type(e).__name__}: {str(e)[:110]}")
        return None


def bits(cs):
    names = {0: "ORUNDETECT", 1: "STICKYORUN", 4: "STICKYCMP", 5: "STICKYERR", 6: "READOK",
             7: "WDATAERR", 28: "CDBGPWRUPREQ", 29: "CDBGPWRUPACK", 30: "CSYSPWRUPREQ",
             31: "CSYSPWRUPACK", 26: "CDBGRSTREQ", 27: "CDBGRSTACK"}
    return " ".join(n for b, n in names.items() if cs & (1 << b))


probes = DebugProbeAggregator.get_all_connected_probes()
if not probes:
    sys.exit("no probe")
p = probes[0]
from pyocd.core.session import Session
_session = Session(p, auto_open=False)
p.open()
print("probe:", p.description, p.unique_id)
p.connect(DebugProbe.Protocol.SWD)
p.set_clock(1_000_000)

p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
p.swj_sequence(16, 0xE79E)
p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
p.swj_sequence(3, 0)
dpidr = tryit("DPIDR", lambda: p.read_dp(DPIDR))
if dpidr is not None:
    print(f"  version={(dpidr >> 12) & 0xF} partno={(dpidr >> 20) & 0xFF:#x} designer={(dpidr >> 1) & 0x7FF:#x} min={(dpidr >> 16) & 1}")

tryit("ABORT clear sticky", lambda: p.write_dp(ABORT, 0x1E))
cs0 = tryit("CTRL/STAT (before power-up)", lambda: p.read_dp(CTRLSTAT))
if cs0 is not None:
    print("  flags:", bits(cs0))

tryit("CTRL/STAT write PWRUPREQ", lambda: p.write_dp(CTRLSTAT, 0x50000000))
import time
for i in range(6):
    time.sleep(0.05)
    cs = tryit(f"CTRL/STAT poll {i}", lambda: p.read_dp(CTRLSTAT))
    if cs is not None:
        print("  flags:", bits(cs))
        if cs & (1 << 29) and cs & (1 << 31):
            break

# DPv2 TARGETID (DP bank 2, reg 0x4): identifies the exact silicon part
tryit("SELECT bank2", lambda: p.write_dp(SELECT, 0x2))
tid = tryit("TARGETID", lambda: p.read_dp(0x4))
if tid is not None:
    print(f"  TARGETID: part={(tid >> 12) & 0xFFFF:#06x} rev={(tid >> 28) & 0xF:#x} designer={(tid >> 1) & 0x7FF:#x}")
tryit("SELECT bank0", lambda: p.write_dp(SELECT, 0x00))

# AP IDR registers: AP#0 and AP#1 (bank 0xF, reg 0xC -> address 0xFC)
for ap in (0, 1):
    tryit(f"SELECT AP{ap} bank F", lambda ap=ap: p.write_dp(SELECT, (ap << 24) | 0xF0))
    idr = tryit(f"AP{ap} IDR", lambda: p.read_ap(0xC))
    if idr is not None:
        print(f"  AP{ap} IDR={idr:#010x}")
    cs = tryit(f"CTRL/STAT after AP{ap}", lambda: p.read_dp(CTRLSTAT))
    if cs is not None:
        print("  flags:", bits(cs))
        if cs & (1 << 5):
            tryit("ABORT clear sticky", lambda: p.write_dp(ABORT, 0x1E))
    tryit("SELECT 0", lambda: p.write_dp(SELECT, 0))

p.disconnect()
p.close()
