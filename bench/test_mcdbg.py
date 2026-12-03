#!/usr/bin/env python3
"""
test_mcdbg.py -- OFFLINE tests (no board, no probe) for the error handling in bench/mcdbg.py.

Run:  python bench\\test_mcdbg.py
Every raw error string below was captured on the real board; if pyOCD changes its wording, this fails
and tells you which message stopped being recognised.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcdbg  # noqa: E402
from mcdbg import McError, check_hex, classify  # noqa: E402

REAL_STRINGS = [  # (captured text, expected exit code)
    ("No available debug probes are connected", mcdbg.EXIT_NO_PROBE),
    ("no debug probe found", mcdbg.EXIT_NO_PROBE),
    ("pyocd.core.exceptions.TransferError: Error while running debug sequence 'DebugPortSetup' "
     "(core Cortex-M7): SWD/JTAG communication failure (No ACK); check USB cable", mcdbg.EXIT_NO_ACK),
    ("TransferFaultError: Memory transfer fault (Error while running debug sequence 'DebugPortStart' "
     "(core Cortex-M7): Memory transfer fault (SWD/JTAG communication failure (FAULT ACK)) "
     "@ 0x44000100-0x44000103)", mcdbg.EXIT_LOCKED),
    ("Transfer error while reading AHB-AP#0 ROM table: Memory transfer fault (FAULT ACK)",
     mcdbg.EXIT_LOCKED),
    ("Error while initing target: No cores were discovered!", mcdbg.EXIT_LOCKED),
    ("PermissionError: [Errno 13] Permission denied: '\\\\key.bin'", mcdbg.EXIT_CHIP_ERASE),
    ("something nobody has seen before", mcdbg.EXIT_OTHER),
]


def test_classify():
    for text, want in REAL_STRINGS:
        got = classify(RuntimeError(text)).code
        assert got == want, f"classify({text[:50]!r}) -> {got}, expected {want}"
    e = McError(3, "w", "c", "f")
    assert classify(e) is e, "an McError must pass through unchanged"


def test_report_has_three_parts():
    import io
    buf = io.StringIO()
    classify(RuntimeError("SWD/JTAG communication failure (No ACK)")).report(buf)
    out = buf.getvalue()
    for key in ("ERROR (exit 3)", "likely cause", "what to do"):
        assert key in out, f"report() is missing {key!r}"


def _expect_code(path, code):
    try:
        check_hex(path)
    except McError as e:
        assert e.code == code, f"{path}: exit {e.code}, expected {code}"
        return
    raise AssertionError(f"{path}: check_hex accepted a bad image")


def test_check_hex():
    from intelhex import IntelHex
    d = tempfile.mkdtemp()
    _expect_code(os.path.join(d, "missing.hex"), mcdbg.EXIT_BAD_HEX)

    empty = os.path.join(d, "empty.hex")
    open(empty, "w").write(":00000001FF\n")
    _expect_code(empty, mcdbg.EXIT_BAD_HEX)

    garbage = os.path.join(d, "garbage.hex")
    open(garbage, "w").write("this is not hex\n")
    _expect_code(garbage, mcdbg.EXIT_BAD_HEX)

    low = IntelHex()
    low[0x00000000] = 1                                # ITCM address, not boot flash
    p = os.path.join(d, "low.hex")
    low.write_hex_file(p)
    _expect_code(p, mcdbg.EXIT_BAD_HEX)

    big = IntelHex()
    big[mcdbg.FLASH_BASE + mcdbg.FLASH_SIZE] = 1       # one byte past the 128 KiB window
    p = os.path.join(d, "big.hex")
    big.write_hex_file(p)
    _expect_code(p, mcdbg.EXIT_BAD_HEX)

    ok = IntelHex()
    for i in range(16):
        ok[mcdbg.FLASH_BASE + i] = i
    p = os.path.join(d, "ok.hex")
    ok.write_hex_file(p)
    ih, lo, hi = check_hex(p)
    assert (lo, hi) == (mcdbg.FLASH_BASE, mcdbg.FLASH_BASE + 16)


def test_real_images_if_present():
    """The images actually flashed on the bench must pass the pre-flight check."""
    for rel in (r"..\megacan-known-good\app\build\zephyr\zephyr.hex", r"phyprobe\build\zephyr\zephyr.hex"):
        path = os.path.join(mcdbg.REPO, rel)
        if os.path.isfile(path):
            check_hex(path)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL  {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
