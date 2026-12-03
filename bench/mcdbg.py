"""
mcdbg.py -- shared helpers for flash.py and bench/coldplug.py (MEGA-CAN, PIC32CZ CA80, Pi Debug Probe).

WHAT THIS GIVES YOU
  * one place for the chip constants (flash map, erase unit, DSU addresses, exit codes);
  * McError: an error that always says WHAT happened, the LIKELY CAUSE and WHAT TO DO;
  * classify(): turns the raw pyOCD / OS exception strings we have actually seen on this
    board into the right McError (so the fix is on screen instead of a stack trace);
  * check_hex(): refuses a bad image BEFORE anything on the chip is touched.

STATUS (2026-11-17, bench-tested on the V1 board unless marked "offline")
  WORKS : classify() on every error string captured in BRINGUP_SESSION_NOTES.md (offline test:
          bench/test_mcdbg.py); check_hex() on a good image, a missing file, an empty file and an
          image outside the flash (offline test); the real-hardware paths are exercised by
          flash.py and bench/coldplug.py.
  NOT TESTED: the 'probe unplugged mid-flash' path (classified as "other", message tells you to
          re-park and reflash).

V2 NOTES
  * The 4 KiB erase unit and the 128 KiB flash window below come from the DFP + a measured test
    erase on this chip; recheck them if the part number changes (the BOM spelled the MCU four
    ways, see V2_LESSONS_LEARNED.md B5).
  * With an nRESET-capable probe wired to J2-10, pyOCD's normal connect works and
    bench/coldplug.py is not needed (see FLASHING_AND_DEBUG_GUIDE.md).
"""
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = "pic32cz8110ca80208"
PACK = os.path.join(REPO, "Microchip.PIC32CZ-CA80_DFP.1.7.219.pack")

# --- chip facts (DFP memory map FCR_BFM; erase unit measured 2026-11-17) -----------------------
FLASH_BASE = 0x08000000
FLASH_SIZE = 0x20000        # 128 KiB boot flash as the DFP declares it
ERASE_UNIT = 0x1000         # the chip erases 4 KiB per FCW erase command...
#   ...but pyOCD's flash model says "sector = 0x20000", so pyOCD's own erase clears only the FIRST
#   4 KiB and everything after is programmed over old data (new AND old). That is why flash.py
#   erases every 4 KiB block itself. See FLASHING_AND_DEBUG_GUIDE.md "The flash-erase bug".
SRAM_LO, SRAM_HI = 0x20000000, 0x20100000

DSU_STATUSA = 0x44000100    # CRSTEXT bits (0x300) set = CPU parked in reset extension
CRSTEXT_MASK = 0x300

# --- exit codes (so a script or a human can tell failures apart) -------------------------------
EXIT_OK = 0
EXIT_OTHER = 1
EXIT_NO_PROBE = 2
EXIT_NO_ACK = 3
EXIT_LOCKED = 4
EXIT_BAD_HEX = 5
EXIT_ERASE = 6
EXIT_VERIFY = 7
EXIT_CHIP_ERASE = 8
EXIT_NOT_PARKED = 9

GUIDE = "docs/FLASHING_AND_DEBUG_GUIDE.md"


class McError(Exception):
    """A failure we predicted. Carries an exit code and the three things a person needs."""

    def __init__(self, code, what, cause, fix):
        super().__init__(what)
        self.code, self.what, self.cause, self.fix = code, what, cause, fix

    def report(self, file=None):
        import sys
        out = file or sys.stderr
        print(f"\nERROR (exit {self.code}): {self.what}", file=out)
        print(f"  likely cause : {self.cause}", file=out)
        print(f"  what to do   : {self.fix}", file=out)
        print(f"  more         : {GUIDE} (section 'Error messages')", file=out)


def classify(exc):
    """Map a raw exception (as pyOCD / the OS raise it on this board) to an McError.

    The substrings are the ones actually captured on the bench; each is in test_mcdbg.py.
    """
    if isinstance(exc, McError):
        return exc
    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    if "no available debug probes" in low or "no debug probe" in low:
        return McError(EXIT_NO_PROBE, "no debug probe found",
                       "the Pi Debug Probe's USB cable is unplugged, it is re-enumerating, or another "
                       "program (pyocd, VS Code debugger, an old script) is holding it",
                       "replug the probe USB, wait 5 s, run 'pyocd list'; close other pyOCD sessions")
    if "key.bin" in low or ("permissionerror" in low and "\\key" in low):
        return McError(EXIT_CHIP_ERASE, "the DFP's whole-chip erase cannot run on Windows",
                       "its FlashEraseChip sequence writes a keyword file to the drive root (\\key.bin)",
                       "do not use chip erase; flash.py erases the image's 4 KiB blocks instead")
    if "no ack" in low:
        return McError(EXIT_NO_ACK, "the chip did not answer on SWD (No ACK)",
                       "board unpowered, D cable not on the probe, or SD/SC wires loose or swapped "
                       "(J2-2 = SWDIO, J2-4 = SWCLK, J2-19 = GND)",
                       "check the supply is ON, the D cable is in the probe's D socket, and the grabbers "
                       "are seated; then retry")
    if ("fault ack" in low or "memory transfer fault" in low or "no cores were discovered" in low
            or "transfer fault while initing" in low):
        return McError(EXIT_LOCKED, "the debug link is up but the chip refuses memory access (FAULT ACK)",
                       "a programmed chip that has left the boot ROM is not debuggable without the ROM "
                       "'park' handshake, and the Pi Debug Probe has no nRESET to do it",
                       "park the chip first: run 'python bench\\coldplug.py' (hold SW1, release on the "
                       "beeps), then run this command again straight away WITHOUT power-cycling")
    return McError(EXIT_OTHER, f"unexpected failure: {text[:160]}",
                   "not one of the failures seen so far on this board",
                   "re-park (bench\\coldplug.py) and retry once; if it repeats, copy the full output into "
                   "BRINGUP_SESSION_NOTES.md section 10 before changing anything")


def check_hex(path):
    """Validate an Intel-HEX image before touching the chip. Returns (IntelHex, lo, hi)."""
    if not os.path.isfile(path):
        raise McError(EXIT_BAD_HEX, f"image not found: {path}",
                      "wrong path, or the app was never built (or the build folder was cleaned)",
                      "build it: west build -p always -b mega_can <app> -d <app>/build  (from C:\\zephyr)")
    try:
        from intelhex import IntelHex
        ih = IntelHex(path)
        segs = ih.segments()
    except Exception as e:  # noqa: BLE001
        raise McError(EXIT_BAD_HEX, f"cannot parse {path}: {type(e).__name__}",
                      "not an Intel-HEX file (maybe a .bin or .elf)", "pass build/zephyr/zephyr.hex") from e
    if not segs:
        raise McError(EXIT_BAD_HEX, f"{path} contains no data", "empty or truncated file",
                      "rebuild the app")
    lo, hi = min(a for a, _ in segs), max(b for _, b in segs)
    if lo < FLASH_BASE or hi > FLASH_BASE + FLASH_SIZE:
        raise McError(EXIT_BAD_HEX,
                      f"image spans {lo:#010x}-{hi:#010x}, outside the boot flash "
                      f"{FLASH_BASE:#010x}-{FLASH_BASE + FLASH_SIZE:#010x}",
                      "built for another flash address, or the board's flash size in the .dts is wrong "
                      "(the dts says 72 MB; the DFP says 128 KiB boot flash)",
                      "check the app's linker/dts; this tool only programs the DFP's boot flash window")
    if len(segs) > 1:
        # Zephyr builds one contiguous image; several segments would hide gaps from the verify step.
        print(f"[note] {path} has {len(segs)} separate segments; gaps verify as 0xFF")
    return ih, lo, hi
