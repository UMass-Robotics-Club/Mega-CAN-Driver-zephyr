#!/usr/bin/env python3
"""
hold_swclk_low.py -- emulate the DFP's "ResetExtension" on a probe WITHOUT an nRESET wire.

The PIC32CZ CA DFP connects via ResetToPark: pull nRESET low, hold SWCLK low, release nRESET.
Releasing reset with SWCLK low parks the CPU in "CPU reset extension" (DSU STATUSA.CRSTEXT)
before the boot ROM starts the app. Then ExitResetExtension (DSU @ 0x44000100) asks the boot
ROM to hand over to the debugger.

The Raspberry Pi Debug Probe has no nRESET wire, so that never happens: the app runs and every
DSU access returns FAULT ACK. Workaround: drive SWCLK low with the probe, POWER-CYCLE the board
(power-on reset release == the nRESET release), then let a normal pyOCD connect run.

Usage:  python bench/hold_swclk_low.py [seconds]      (default 45)
        -> power-cycle the board while it holds, then run the pyocd command it prints.
"""
import sys
import time

from pyocd.core.helpers import ConnectHelper
from pyocd.core.session import Session
from pyocd.probe.debug_probe import DebugProbe

SWCLK = 0x01  # CMSIS-DAP pin bit: SWCLK/TCK

secs = int(sys.argv[1]) if len(sys.argv) > 1 else 45
probes = ConnectHelper.get_all_connected_probes(blocking=False)
if not probes:
    print("no debug probe found", file=sys.stderr)
    sys.exit(2)
probe = probes[0]
Session(probe, auto_open=False)                 # binds probe.session (needed by probe.open)
probe.open()
probe.connect(DebugProbe.Protocol.SWD)          # DAP_Connect: pins become driven outputs
probe._link.pin_access(SWCLK, 0)                # drive SWCLK low (mask, value)
pins = probe._link.pin_access(0, 0)             # read back all pins
print(f"[hold] SWCLK driven LOW (pin readback 0x{pins:02x}, bit0 = SWCLK)")
print(f"[hold] POWER-CYCLE THE BOARD NOW (OFF 2 s, ON). Holding for {secs} s ...", flush=True)
for left in range(secs, 0, -5):
    time.sleep(min(5, left))
    print(f"[hold] {max(left - 5, 0)} s left", flush=True)
probe._link.pin_access(SWCLK, SWCLK)            # release (SWCLK high, idle)
probe.disconnect()
probe.close()
print("[hold] released. CPU should now be parked in reset extension; connect with pyocd.")
