#!/usr/bin/env python3
"""
flash.py -- program a Zephyr image into the PIC32CZ CA80 boot flash over SWD (pyOCD + Microchip DFP),
erasing properly, verifying by read-back, and explaining every failure we have seen.

USAGE
    python flash.py [image.hex] [--regs]
        image.hex   default build/zephyr/zephyr.hex
        --regs      print PC/LR/SP, fault and clock registers and the DSU state before programming

HOW TO USE IT ON THIS BOARD (details: FLASHING_AND_DEBUG_GUIDE.md)
    1. Chip never programmed, or you have an nRESET-capable probe wired to J2-10: just run this.
    2. Otherwise (Pi Debug Probe, programmed chip): park the chip first
           python bench\\coldplug.py        # hold SW1, release on the beeps
       then run this straight away, no power-cycle in between.
    3. To RUN the new image: supply OFF, unplug D from the probe, power on. A debugger attached at
       power-up changes how the boot ROM hands over, and the app will not run normally.

WHAT WAS WRONG WITH THE ORIGINAL flash.py (fixed here, 2026-11-17)
    The DFP/pyOCD describe the boot flash as ONE 128 KiB erase sector, but the chip erases 4 KiB per
    command. pyOCD's "sector erase" therefore cleared only the first 4 KiB and the rest of the image
    was programmed over old data (new AND old), silently ("[flash] done." printed anyway). Only a
    flash onto a BLANK chip could come out correct. This version erases every 4 KiB block itself,
    checks they read 0xFF, programs, then reads the flash back and compares it with the hex.

STATUS / TESTED (V1 board, 2026-11-17)
    WORKS : park (coldplug.py) -> this script -> [erase] all 0xFF -> [verify] PASS, 38548-byte image.
    WORKS : error paths classified in bench/mcdbg.py (offline test: python bench\\test_mcdbg.py).
    DOES NOT WORK: the DFP's whole-chip erase on Windows (writes \\key.bin to the drive root,
            PermissionError), so chip erase is deliberately not offered.
    NOT TESTED: flashing an image larger than 128 KiB (the DFP only maps 128 KiB of boot flash);
            flashing with an nRESET probe (no such probe on hand yet).

V2: wire nRESET to a standard 10-pin SWD header and use a probe with nRESET (PICkit 5 / J-Link /
    Atmel-ICE) so pyOCD's own connect parks the chip; coldplug.py then becomes unnecessary.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "bench"))

from mcdbg import (CRSTEXT_MASK, DSU_STATUSA, ERASE_UNIT, EXIT_ERASE, EXIT_NOT_PARKED, EXIT_OK,  # noqa: E402
                   EXIT_VERIFY, FLASH_BASE, FLASH_SIZE, PACK, SRAM_HI, SRAM_LO, TARGET, McError,
                   check_hex, classify)

DEFAULT_HEX = os.path.join(HERE, "build", "zephyr", "zephyr.hex")
REGS = [
    ("CFSR", 0xE000ED28), ("HFSR", 0xE000ED2C),
    ("OSCCTRL_STATUS", 0x44040010), ("XOSCCTRLA", 0x44040014), ("PLL0CTRL", 0x44040040),
    ("GCLK_GENCTRL0", 0x44050020), ("GCLK_GENCTRL1", 0x44050024), ("GCLK_GENCTRL2", 0x44050028),
    ("SUPC_STATUS", 0x4402000C), ("DSU_STATUSA", DSU_STATUSA), ("DSU_DAL", 0x44000124),
]


def print_regs(t):
    print("[regs] core state:", t.get_state())
    for name in ("pc", "lr", "xpsr", "sp"):
        try:
            print(f"  {name:15s} = {t.read_core_register(name):#010x}")
        except Exception as e:  # noqa: BLE001
            print(f"  {name:15s} : unreadable ({type(e).__name__})")
    for name, addr in REGS:
        try:
            print(f"  {name:15s} @{addr:#010x} = {t.read32(addr):#010x}")
        except Exception as e:  # noqa: BLE001
            print(f"  {name:15s} @{addr:#010x} : unreadable ({type(e).__name__})")


def ensure_halted(t):
    """Normally the ROM hand-off after a park leaves the core halted. Never reset the chip here."""
    from pyocd.core.target import Target
    if t.get_state() == Target.State.HALTED:
        return
    t.halt()
    if t.get_state() != Target.State.HALTED:
        raise McError(EXIT_NOT_PARKED, "the core would not halt",
                      "the chip is running its app and was not parked",
                      "run 'python bench\\coldplug.py' first, then this command again immediately")


def erase_blocks(t, lo, hi):
    """Erase every 4 KiB block the image touches (pyOCD's own erase only clears the first 4 KiB)."""
    start, end = lo & ~(ERASE_UNIT - 1), (hi + ERASE_UNIT - 1) & ~(ERASE_UNIT - 1)
    flash = t.memory_map.get_region_for_address(lo).flash
    flash.init(flash.Operation.ERASE)
    try:
        for addr in range(start, end, ERASE_UNIT):
            flash.erase_sector(addr)
    finally:
        flash.uninit()
    data = t.read_memory_block8(start, end - start)
    bad = next((i for i, b in enumerate(data) if b != 0xFF), None)
    if bad is not None:
        raise McError(EXIT_ERASE, f"erase did not blank the flash (first non-0xFF byte at {start + bad:#010x})",
                      "flash write-protect (FCW LBWP/UBWP), a locked boot config, or a failed erase "
                      "command (the DFP's erase sequence does not check the controller's error bits)",
                      "read FCW_STATUS (0x44002018) with bench\\dsu_read.py; erase one block by hand "
                      "with bench\\erase_test.py logic; see the guide, 'The flash-erase bug'")
    print(f"[erase] {start:#010x}-{end:#010x} in {ERASE_UNIT // 1024} KiB blocks: all 0xFF")


def verify(t, ih, lo, hi):
    want = bytes(ih[a] for a in range(lo, hi))
    got = bytes(t.read_memory_block8(lo, hi - lo))
    diff = [i for i in range(len(want)) if want[i] != got[i]]
    if diff:
        extra_bits = all((got[i] & want[i]) == got[i] for i in diff)
        raise McError(EXIT_VERIFY,
                      f"verify FAILED: {len(diff)} of {len(want)} bytes differ, first at {lo + diff[0]:#010x}",
                      ("every differing byte only lost bits (1->0): data was programmed over unerased "
                       "flash, i.e. the erase did not work" if extra_bits else
                       "the bytes read back are not the bytes written (programming or SWD errors)"),
                      "do NOT run this image. Re-park (coldplug.py) and flash again; if it repeats, run "
                      "bench\\flash_map.py <hex> to see which 1 KiB rows differ")
    print(f"[verify] PASS: {len(want)} bytes read back match {lo:#010x}-{hi:#010x}")


def sanity(t):
    """Cheap checks that the image's vector table is plausible (warnings only)."""
    sp, rv = t.read_memory_block32(FLASH_BASE, 2)
    ok = SRAM_LO <= sp <= SRAM_HI and (rv & 1) and FLASH_BASE <= rv < FLASH_BASE + FLASH_SIZE
    print(f"[vectors] initial SP={sp:#010x}, reset vector={rv:#010x}  {'(plausible)' if ok else '(WARNING: looks wrong)'}")
    if not ok:
        print("          the image at 0x08000000 is not a Cortex-M vector table for this flash/RAM map; "
              "it will not boot")


def main():
    ap = argparse.ArgumentParser(description="Flash a Zephyr hex into the PIC32CZ CA80 (MEGA-CAN).")
    ap.add_argument("hexfile", nargs="?", default=DEFAULT_HEX)
    ap.add_argument("--regs", action="store_true", help="print registers before programming")
    args = ap.parse_args()

    ih, lo, hi = check_hex(args.hexfile)             # refuses a bad image before touching the chip
    print(f"[image] {args.hexfile}: {hi - lo} bytes at {lo:#010x}-{hi:#010x}")
    if not os.path.isfile(PACK):
        raise McError(5, f"DFP pack not found: {PACK}", "the .pack file is missing from the repo root",
                      "restore Microchip.PIC32CZ-CA80_DFP.1.7.219.pack from git")

    from pyocd.core.helpers import ConnectHelper
    from pyocd.flash.file_programmer import FileProgrammer

    opts = {"target_override": TARGET, "pack": PACK, "frequency": 2000000,
            "connect_mode": "halt", "resume_on_disconnect": False}
    try:
        session = ConnectHelper.session_with_chosen_probe(options=opts)
        if session is None:
            raise McError(2, "no debug probe found", "probe USB unplugged / held by another program",
                          "replug the probe USB, wait 5 s, run 'pyocd list'")
        with session:
            t = session.board.target
            ensure_halted(t)
            if args.regs:
                print_regs(t)
            erase_blocks(t, lo, hi)
            print(f"[flash] programming {args.hexfile}")
            FileProgrammer(session, chip_erase="sector").program(args.hexfile)
            verify(t, ih, lo, hi)
            sanity(t)
    except McError:
        raise
    except Exception as e:  # noqa: BLE001  (every pyOCD / OS failure becomes a classified McError)
        raise classify(e) from e

    print("\n[flash] done and verified.")
    print(">>> To RUN it: supply OFF, UNPLUG D at the probe, then power on. The app does not run")
    print("    normally while a debugger is attached at power-up.")
    return EXIT_OK


if __name__ == "__main__":
    try:
        sys.exit(main())
    except McError as err:
        err.report()
        sys.exit(err.code)
