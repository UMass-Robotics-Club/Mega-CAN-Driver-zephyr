#!/usr/bin/env python3
"""
coldplug.py -- park the PIC32CZ CA80 in "CPU reset extension" so a debugger can get in, using SW1 as
the nRESET the Raspberry Pi Debug Probe does not have.  Run it, then run flash.py straight away.

USAGE   python bench\\coldplug.py [lead_s=12] [hold_s=10]
    board powered ON, D cable in the probe, J2 grabbers on (SD=J2-2, SC=J2-4, GND=J2-19).
    t=0..lead   HOLD SW1 (nRESET, J2-10) before the lead-in ends
    at lead     4 SWCLK pulses, SWCLK left low, then BEEPS: release SW1 on the beeps
    after hold  line reset + connect; prints PARKED or NOT PARKED
    If PARKED: run  python flash.py <image.hex>  immediately.  Do NOT power-cycle and do not run a
    plain 'pyocd commander' first (it resumes the core and the park is lost).

WHY THIS EXISTS (see FLASHING_AND_DEBUG_GUIDE.md)
    A programmed chip that has left the boot ROM refuses every memory access over SWD ("FAULT ACK").
    The DFP's ResetExtension gets in by pulsing nRESET low, toggling SWCLK four times, and releasing
    nRESET with SWCLK low, so the ROM waits for the debugger instead of starting the app.
    The Pi Debug Probe has no nRESET line; a human pressing SW1 replaces it.

STATUS / TESTED (V1 board, 2026-11-17)
    WORKS : 2 of 2 runs with the DFP pulse pattern ended with DSU_STATUSA = 0x000f0f00 (CRSTEXT set)
            and a successful flash/verify straight afterwards.
    DID NOT WORK (kept here so nobody retries them):
      - holding SW1 down DURING the connect: the debug domain loses power (DBGACK stays 0), every
        access faults.  Reset must be RELEASED (with SWCLK low) before connecting.
      - holding SWCLK low through a power-cycle / SW1 release WITHOUT the 4 pulses (4 earlier tries).
      - plain 'attach' modes, 'DebugPortStart' disabled, generic cortex_m target, flash.py retry
        loops, 3 s and 30 s power-off cycles, supply 4.4 V vs 5.0 V: always FAULT ACK on a running chip.
    NOT TESTED: other probes; reliability over many runs; SW1 released very early/late (windows below
        are generous, but the ROM's exact SWCLK sampling time is not documented).

NOTES FOR V2 / MAINTAINERS
    * Uses pyOCD 0.45.1's private probe._link.pin_access() to drive SWCLK; a pyOCD upgrade may rename it.
    * CTRL/STAT 0x50000F00 and the 1 s DBGACK wait copy the DFP's DebugPortConnect.
    * With an nRESET probe this whole script is unnecessary.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcdbg import CRSTEXT_MASK, DSU_STATUSA, EXIT_LOCKED, EXIT_NO_ACK, EXIT_NOT_PARKED, McError, classify  # noqa: E402

try:
    import winsound
except ImportError:  # not Windows: the on-screen message still prints
    winsound = None

SWCLK = 0x01
ABORT, CTRLSTAT, SELECT = 0x0, 0x4, 0x8


def beep(n=3):
    for _ in range(n):
        if winsound:
            winsound.Beep(1200, 250)
        time.sleep(0.15)


def connect_and_read(p):
    """DebugPortSetup + DebugPortConnect as the DFP does them, then read DSU_STATUSA via AP0."""
    p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
    p.swj_sequence(16, 0xE79E)
    p.swj_sequence(51, 0x0007FFFFFFFFFFFF)
    p.swj_sequence(3, 0)
    try:
        dpidr = p.read_dp(0x0)
    except Exception as e:  # noqa: BLE001
        raise McError(EXIT_NO_ACK, "no answer from the chip after the park sequence",
                      "board off, D cable off, or SD/SC loose", "check power and the D cable, rerun") from e
    p.write_dp(ABORT, 0x1E)
    p.write_dp(CTRLSTAT, 0x50000000)
    t0, cs = time.time(), 0
    while time.time() - t0 < 1.5:                     # the DFP waits up to 1 s for both acks
        cs = p.read_dp(CTRLSTAT)
        if (cs & 0xA0000000) == 0xA0000000:
            break
        time.sleep(0.02)
    else:
        raise McError(EXIT_NOT_PARKED, f"debug domain did not power up (CTRL/STAT={cs:#010x})",
                      "SW1 was still held when the script connected (reset low = debug domain off), or "
                      "SW1 was released far too early",
                      "release SW1 on the FIRST beeps and rerun; keep the board powered")
    p.write_dp(CTRLSTAT, 0x50000F00)                  # DFP value: normal transfer mode, all byte lanes
    p.write_dp(ABORT, 0x1E)
    print(f"DPIDR {dpidr:#010x}  CTRL/STAT {p.read_dp(CTRLSTAT):#010x}")
    try:
        p.write_dp(SELECT, 0)
        p.write_ap(0x00, 0x23000002)                  # CSW: word access
        p.write_ap(0x04, DSU_STATUSA)
        return p.read_ap(0x0C)
    except Exception as e:  # noqa: BLE001
        try:
            p.write_dp(ABORT, 0x1E)
        except Exception:  # noqa: BLE001
            pass
        raise McError(EXIT_LOCKED, "debug link up but DSU_STATUSA is not readable (FAULT)",
                      "the chip was NOT parked: the ROM started the app before the debugger got in",
                      "rerun; press SW1 earlier and release it on the beeps") from e


def main():
    lead = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    hold = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    try:
        from pyocd.core.session import Session
        from pyocd.probe.aggregator import DebugProbeAggregator
        from pyocd.probe.debug_probe import DebugProbe
        probes = DebugProbeAggregator.get_all_connected_probes()
        if not probes:
            raise McError(2, "no debug probe found", "probe USB unplugged or held by another program",
                          "replug the probe USB, wait 5 s, run 'pyocd list'")
        p = probes[0]
        Session(p, auto_open=False)                   # binds the session pyOCD needs for open()
        p.open()
        p.connect(DebugProbe.Protocol.SWD)
        link = p._link                                # private API (pyOCD 0.45.1)
    except McError:
        raise
    except Exception as e:  # noqa: BLE001
        raise classify(e) from e

    try:
        print(f"[t=0] armed. HOLD SW1 now ({lead} s lead-in).", flush=True)
        time.sleep(lead)
        link.pin_access(SWCLK, 0)                     # DFP ResetExtension pattern: low, 4 x (high, low)
        for _ in range(4):
            time.sleep(0.001)
            link.pin_access(SWCLK, SWCLK)
            time.sleep(0.001)
            link.pin_access(SWCLK, 0)
        print("[pulses done] SWCLK held LOW. RELEASE SW1 on the beeps.", flush=True)
        end = time.time() + hold
        while time.time() < end:
            beep(3)
            time.sleep(0.6)
        print("[connect] SWCLK was low through the SW1 release; connecting...", flush=True)
        statusa = connect_and_read(p)
    except McError:
        raise
    except Exception as e:  # noqa: BLE001
        raise classify(e) from e
    finally:
        try:
            link.pin_access(SWCLK, SWCLK)             # leave SWCLK idle high
            p.disconnect()
            p.close()
        except Exception:  # noqa: BLE001
            pass

    print(f"DSU_STATUSA = {statusa:#010x}  (CRSTEXT bits {statusa & CRSTEXT_MASK:#x})")
    if (statusa & CRSTEXT_MASK) == CRSTEXT_MASK:
        print("\nPARKED. Run NOW, without power-cycling:  python flash.py <image.hex> [--regs]")
        return 0
    raise McError(EXIT_NOT_PARKED, f"NOT PARKED (DSU_STATUSA={statusa:#010x}, CRSTEXT not set)",
                  "SW1 was not held when the SWCLK pulses ran, or was released before the beeps",
                  "rerun; press and hold SW1 during the lead-in, release on the beeps")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except McError as err:
        err.report()
        sys.exit(err.code)
