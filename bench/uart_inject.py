#!/usr/bin/env python3
r"""
uart_inject.py -- make the RUNNING chip transmit a test string on its console UART (SERCOM0, J4-41),
by writing characters into the SERCOM0 DATA register over SWD. Tests the TX wire to the probe's RX
without depending on what the app prints.

WRITES to the chip: only SERCOM0->DATA (it just transmits characters) plus the DP power-up request and
the AP CSW/TAR registers. No flash, no reset, no halt. The app should be idle or unaffected.

USAGE   python bench\uart_inject.py [count=10] [gap_s=0.5]
    chip running (booted normally), D cable in the probe, J2 grabbers seated, UART cable on J4.
    Run  bench\bringup_watch.ps1  (or PuTTY on COM5) at the same time to see the text arrive.

READING THE RESULT
    text arrives on COM5      -> the TX path (J4-41 -> probe RX), baud and 8N1 are all fine; if the app
                                 itself printed nothing, the app is not printing (or printed before the
                                 watcher started).
    nothing arrives, script says every byte was SENT (DRE/TXC behaved) -> the chip is transmitting but
                                 the characters do not reach the probe: check probe RX on J4-41 (1.27 mm,
                                 easy to be one pin off), GND, that the cable is in the probe's U socket.
    script reports FAULT / No ACK -> see bench\mcdbg.py messages (park / power / D cable).

STATUS (2026-11-18, V1 board, verified known-good bringup running, 4.4 V):
    WORKS : 120-192 bytes written to DATA with DRE ready every time. Received on COM5 ONLY when the
            reader asserts DTR (2550 bytes incl. the 5 test lines). With DTR off the Pi Debug Probe's UART
            bridge drops every byte, which is how this tool found the DTR problem (see
            FLASHING_AND_DEBUG_GUIDE.md section 3.4). Any reader of COM5 must assert DTR.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcdbg import McError, classify  # noqa: E402

SERCOM0 = 0x46000000
INTFLAG = SERCOM0 + 0x18   # bit0 DRE (data register empty), bit1 TXC (transmit complete)
DATA = SERCOM0 + 0x28
ABORT, CTRLSTAT, SELECT = 0x0, 0x4, 0x8


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    gap = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
    try:
        from pyocd.core.session import Session
        from pyocd.probe.aggregator import DebugProbeAggregator
        from pyocd.probe.debug_probe import DebugProbe
        probes = DebugProbeAggregator.get_all_connected_probes()
        if not probes:
            raise McError(2, "no debug probe found", "probe USB unplugged or held by another program",
                          "replug the probe USB, wait 5 s, run 'pyocd list'")
        p = probes[0]
        Session(p, auto_open=False)
        p.open()
        p.connect(DebugProbe.Protocol.SWD)
        p.set_clock(1_000_000)
        p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
        p.swj_sequence(16, 0xE79E)
        p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
        p.swj_sequence(3, 0)
        p.read_dp(0x0)
        p.write_dp(ABORT, 0x1E)
        p.write_dp(CTRLSTAT, 0x50000000)
        time.sleep(0.05)
        p.write_dp(CTRLSTAT, 0x50000F00)
        p.write_dp(ABORT, 0x1E)

        def rd(addr):
            p.write_dp(SELECT, 0)
            p.write_ap(0x00, 0x23000002)
            p.write_ap(0x04, addr)
            return p.read_ap(0x0C)

        def wr(addr, val):
            p.write_dp(SELECT, 0)
            p.write_ap(0x00, 0x23000002)
            p.write_ap(0x04, addr)
            p.write_ap(0x0C, val)

        try:
            flags = rd(INTFLAG)
        except Exception as e:  # noqa: BLE001
            raise classify(e) from e
        print(f"SERCOM0 INTFLAG before = {flags:#04x} (bit0 DRE, bit1 TXC)")
        sent = stuck = 0
        for n in range(count):
            msg = f"MEGA-CAN UART TEST {n + 1}/{count}\r\n"
            for ch in msg.encode():
                t0 = time.time()
                while not (rd(INTFLAG) & 1):          # wait for DRE
                    if time.time() - t0 > 0.1:
                        stuck += 1
                        break
                else:
                    wr(DATA, ch)
                    sent += 1
            print(f"  sent line {n + 1}/{count}", flush=True)
            time.sleep(gap)
        time.sleep(0.05)
        print(f"SERCOM0 INTFLAG after  = {rd(INTFLAG):#04x}")
        print(f"bytes written to DATA: {sent}   (DRE never became ready for {stuck} bytes)")
        p.disconnect()
        p.close()
    except McError:
        raise
    except Exception as e:  # noqa: BLE001
        raise classify(e) from e
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except McError as err:
        err.report()
        sys.exit(err.code)
