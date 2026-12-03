"""Read-only: raw AHB-AP reads of the DSU / boot-ROM command-channel registers and the core.

Run it while SW1 (nRESET) is held, or at any other time, to see which addresses answer.
Nothing is written except the DP power-up request and the CSW/TAR address registers.
Addresses are from Microchip.PIC32CZ-CA80_DFP.pdsc <debugvars>.
"""
import sys
import time

from pyocd.core.session import Session
from pyocd.probe.aggregator import DebugProbeAggregator
from pyocd.probe.debug_probe import DebugProbe

ABORT, CTRLSTAT, SELECT = 0x0, 0x4, 0x8
ADDRS = [
    ("DSU_STATUSA", 0x44000100),
    ("DSU_STATUSB", 0x44000104),
    ("DSU_BCC0", 0x44000110),
    ("DSU_BCC1", 0x44000114),
    ("DSU_DAL", 0x44000124),
    ("FCW_STATUS", 0x44002018),
    ("CPUID", 0xE000ED00),
    ("DHCSR", 0xE000EDF0),
]


def flags(cs):
    names = {5: "STICKYERR", 29: "DBGACK", 31: "SYSACK"}
    return ",".join(n for b, n in names.items() if cs & (1 << b))


probes = DebugProbeAggregator.get_all_connected_probes()
if not probes:
    sys.exit("no probe")
p = probes[0]
_session = Session(p, auto_open=False)
p.open()
p.connect(DebugProbe.Protocol.SWD)
p.set_clock(1_000_000)
rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 3

for r in range(rounds):
    print(f"--- round {r + 1}  {time.strftime('%H:%M:%S')}")
    p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
    p.swj_sequence(16, 0xE79E)
    p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
    p.swj_sequence(3, 0)
    try:
        dpidr = p.read_dp(0x0)
    except Exception as e:  # noqa: BLE001
        print(f"DPIDR: {type(e).__name__}: {str(e)[:90]}")
        time.sleep(1)
        continue
    p.write_dp(ABORT, 0x1E)
    p.write_dp(CTRLSTAT, 0x50000000)
    time.sleep(0.05)
    cs = p.read_dp(CTRLSTAT)
    print(f"DPIDR {dpidr:#010x}  CTRL/STAT {cs:#010x} [{flags(cs)}]")
    for ap in (0, 1):
        for name, addr in ADDRS:
            try:
                p.write_dp(SELECT, (ap << 24))
                p.write_ap(0x00, 0x23000002)  # CSW: word access
                p.write_ap(0x04, addr)        # TAR
                v = p.read_ap(0x0C)           # DRW
                print(f"AP{ap} {name:12s} @{addr:#010x} = {v:#010x}")
            except Exception as e:  # noqa: BLE001
                print(f"AP{ap} {name:12s} @{addr:#010x} : {type(e).__name__}")
                try:
                    p.write_dp(ABORT, 0x1E)
                except Exception:  # noqa: BLE001
                    pass
    time.sleep(1)

p.disconnect()
p.close()
