"""Read-only: M_CAN status of a CAN instance on the RUNNING chip (attach, no halt, no writes).

Why: tells WHY frames fail without probing the transceiver pins. PSR.LEC (last error code):
  0 no error, 1 stuff, 2 form, 3 ACK (we sent, the transceiver echoed it back fine, but
  NOBODY acknowledged = wiring/termination/motor/bit rate), 4 bit1, 5 bit0 (what we sent
  is not what came back on RX = transceiver in standby, unpowered, TX/RX path, bus shorted),
  6 CRC, 7 no change since last read.
Usage: python bench\\can_status.py [can0..can5]   (default can2 = header P3, silkscreen CAN3)
Note: reading PSR clears LEC to 7, so the first read is the informative one.
"""
import sys
from pathlib import Path

from pyocd.core.helpers import ConnectHelper

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flash  # noqa: E402  TARGET, PACK

# M_CAN register bases from boards/microchip/mega_can/mega_can.dts
BASES = {"can0": 0x45060000, "can1": 0x46060000, "can2": 0x46062000,
         "can3": 0x45860000, "can4": None, "can5": None}
STB_GPIO = {"can0": ("B", 11), "can1": ("B", 10), "can2": ("B", 6),
            "can3": ("B", 21), "can4": ("A", 28), "can5": ("A", 24)}
LEC = {0: "no error", 1: "STUFF error", 2: "FORM error",
       3: "ACK error (frame sent and echoed, nobody acknowledged)",
       4: "BIT1 error (sent recessive, read dominant)",
       5: "BIT0 error (sent dominant, read recessive: TX not coming back on RX)",
       6: "CRC error", 7: "no change since last read"}
ACT = {0: "synchronizing", 1: "idle", 2: "receiver", 3: "transmitter"}
PORT_BASE = 0x44840000  # PORT group A; group n at +0x80*n (DS60001749L PORT)

name = sys.argv[1] if len(sys.argv) > 1 else "can2"
base = BASES.get(name)
if base is None:
    sys.exit(f"{name}: base address not in this script yet (see mega_can.dts)")

opts = {"target_override": flash.TARGET, "pack": flash.PACK, "frequency": 1000000,
        "connect_mode": "attach", "resume_on_disconnect": True}
s = ConnectHelper.session_with_chosen_probe(options=opts)
if s is None:
    sys.exit("no probe")
with s:
    t = s.target
    psr = t.read32(base + 0x44)
    ecr = t.read32(base + 0x40)
    cccr = t.read32(base + 0x18)
    nbtp = t.read32(base + 0x1C)
    ir = t.read32(base + 0x50)
    print(f"{name} @ 0x{base:08x}")
    print(f"  PSR  0x{psr:08x}: LEC={psr & 7} -> {LEC[psr & 7]}")
    print(f"        ACT={ACT[(psr >> 3) & 3]}  error-passive={(psr >> 5) & 1}  "
          f"warning={(psr >> 6) & 1}  BUS-OFF={(psr >> 7) & 1}")
    print(f"  ECR  0x{ecr:08x}: TEC={ecr & 0xff}  REC={(ecr >> 8) & 0x7f}  RP={(ecr >> 15) & 1}  "
          f"CEL={(ecr >> 16) & 0xff}")
    print(f"  CCCR 0x{cccr:08x}: INIT={cccr & 1}  CCE={(cccr >> 1) & 1}  MON={(cccr >> 5) & 1}  "
          f"TEST={(cccr >> 7) & 1}  FDOE={(cccr >> 8) & 1}")
    brp, tseg1, tseg2 = ((nbtp >> 16) & 0x1ff) + 1, ((nbtp >> 8) & 0xff) + 1, (nbtp & 0x7f) + 1
    print(f"  NBTP 0x{nbtp:08x}: prescaler {brp}, {1 + tseg1 + tseg2} tq/bit "
          f"(sample point {100 * (1 + tseg1) / (1 + tseg1 + tseg2):.0f}%)")
    print(f"  IR   0x{ir:08x}")
    grp, pin = STB_GPIO[name]
    pb = PORT_BASE + 0x80 * "ABCDEFG".index(grp)
    out = (t.read32(pb + 0x10) >> pin) & 1   # OUT
    dr = (t.read32(pb + 0x00) >> pin) & 1    # DIR
    inp = (t.read32(pb + 0x20) >> pin) & 1   # IN
    print(f"  STB P{grp}{pin}: DIR={'out' if dr else 'in'} OUT={out} IN={inp}  "
          f"({'STANDBY (bus off)' if inp else 'normal (transceiver awake)'})")
