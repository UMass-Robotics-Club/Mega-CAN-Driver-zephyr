#!/usr/bin/env python3
"""
scope.py -- drive the Siglent SDS1202X-E over USB (SCPI) for MEGA-CAN bring-up.

Hookup:  CH1 -> U1 output (24 MHz MCU oscillator)     CH2 -> J4-41 (SERCOM0 UART TX, PC0)
         both probe grounds -> board GND. Probes x10, scope channel probe setting x10.

Needs the scope on the WinUSB driver (Zadig) and the venv C:\\zephyr\\.scope-venv
(pyvisa, pyvisa-py, pyusb, libusb-package, numpy).

  python bench\\scope.py idn        # who is connected
  python bench\\scope.py clock      # CH1 frequency / levels, CH2 DC level (board running)
  python bench\\scope.py uart [s]   # arm single-shot on CH2, POWER-CYCLE, decode 115200 8N1
"""
import os
import sys
import time

import libusb_package

os.environ["PATH"] = os.path.dirname(libusb_package.get_library_path()) + os.pathsep + os.environ["PATH"]
import numpy as np  # noqa: E402
import pyvisa  # noqa: E402

RES = "USB0::0xF4ED::0xEE3A::SDS1EDEC5R3663::INSTR"
BAUD = 115200


def open_scope():
    rm = pyvisa.ResourceManager("@py")
    s = rm.open_resource(RES)
    s.timeout = 20000
    s.chunk_size = 1024 * 1024
    return s


def q(s, cmd):
    r = s.query(cmd).strip()
    print(f"  {cmd:<22} -> {r}")
    return r


def val(resp):
    """'C1:PAVA FREQ,2.400003E+07Hz' -> 2.400003e7 (or None for ****)."""
    tok = resp.split(",")[-1]
    num = "".join(ch for ch in tok if ch in "0123456789.eE+-")
    try:
        return float(num)
    except ValueError:
        return None


def cmd_idn():
    s = open_scope()
    q(s, "*IDN?")


def cmd_clock():
    s = open_scope()
    print("[clock] configuring CH1 for a 3.3 V, 24 MHz clock")
    for c in ["CHDR OFF", "C1:TRA ON", "C2:TRA ON", "C1:ATTN 10", "C2:ATTN 10",
              "C1:CPL D1M", "C2:CPL D1M", "C1:VDIV 1V", "C1:OFST -1.65V",
              "C2:VDIV 1V", "C2:OFST -1.65V", "TDIV 20NS", "TRMD AUTO",
              "TRSE EDGE,SR,C1,HT,OFF", "C1:TRLV 1.65V"]:
        s.write(c)
    time.sleep(2.0)
    print("[clock] CH1 (U1 output):")
    f = val(q(s, "C1:PAVA? FREQ"))
    pk = val(q(s, "C1:PAVA? PKPK"))
    q(s, "C1:PAVA? MAX")
    q(s, "C1:PAVA? MIN")
    q(s, "C1:PAVA? DUTY")
    print("[clock] CH2 (J4-41 UART TX) DC level:")
    s.write("TDIV 1MS")
    time.sleep(1.5)
    m = val(q(s, "C2:PAVA? MEAN"))
    print("\n[clock] VERDICT")
    if f and 23.9e6 < f < 24.1e6 and pk and pk > 2.0:
        print(f"  U1: OK -- {f/1e6:.4f} MHz, {pk:.2f} Vpp")
    elif f:
        print(f"  U1: SUSPECT -- {f/1e6:.4f} MHz, {pk} Vpp (want 24.000 MHz, ~3.3 Vpp)")
    else:
        print(f"  U1: NO CLOCK measured (pkpk {pk}) -- MCU has no 24 MHz reference")
    if m is not None:
        state = "idle-high (SERCOM0 TX configured)" if m > 2.5 else \
                "LOW (held low / not driven high)" if m < 0.5 else "mid-level (floating?)"
        print(f"  J4-41: {m:.2f} V mean -> {state}")
    s.write("TRMD AUTO")


def decode_uart(t, v, baud):
    thr = (np.max(v) + np.min(v)) / 2
    bits = v > thr
    dt = t[1] - t[0]
    bit = 1.0 / baud
    i, out = 0, []
    n = len(bits)
    while i < n - 1:
        if bits[i] and not bits[i + 1]:          # falling edge = start bit
            start = t[i + 1]
            byte = 0
            ok = True
            for b in range(8):
                k = int((start + (1.5 + b) * bit - t[0]) / dt)
                if k >= n:
                    ok = False
                    break
                byte |= int(bits[k]) << b
            kstop = int((start + 9.5 * bit - t[0]) / dt)
            if ok and kstop < n and bits[kstop]:
                out.append(byte)
            i = int((start + 9.0 * bit - t[0]) / dt)   # skip to stop bit
        else:
            i += 1
    return out, thr


def cmd_uart(wait_s):
    s = open_scope()
    print("[uart] CH2 single-shot, falling edge 1.6 V, 10 ms/div (140 ms window), 700k points")
    for c in ["CHDR OFF", "C2:TRA ON", "C2:ATTN 10", "C2:CPL D1M", "C2:VDIV 1V",
              "C2:OFST -1.65V", "TDIV 10MS", "MSIZ 700K",
              "TRSE EDGE,SR,C2,HT,OFF", "C2:TRSL NEG", "C2:TRLV 1.6V", "TRMD SINGLE", "ARM"]:
        s.write(c)
    time.sleep(1.0)
    print(f"[uart] ARMED. POWER-CYCLE THE BOARD NOW (waiting up to {wait_s} s)", flush=True)
    t0 = time.time()
    trig = False
    while time.time() - t0 < wait_s:
        st = s.query("SAST?").strip()
        if "Stop" in st or "Trig" in st:
            trig = True
            break
        time.sleep(0.3)
    if not trig:
        print("[uart] NO TRIGGER: J4-41 never went low -> the board sent nothing on UART TX.")
        s.write("TRMD AUTO")
        return
    print(f"[uart] TRIGGERED after {time.time()-t0:.1f} s ({st})")
    vdiv = val(q(s, "C2:VDIV?"))
    ofst = val(q(s, "C2:OFST?"))
    sara = val(q(s, "SARA?"))
    tdiv = val(q(s, "TDIV?"))
    s.write("WFSU SP,0,NP,0,FP,0")
    s.write("C2:WF? DAT2")
    raw = s.read_raw()
    hdr = raw.find(b"#9")
    nbytes = int(raw[hdr + 2:hdr + 11])
    data = np.frombuffer(raw[hdr + 11:hdr + 11 + nbytes], dtype=np.int8).astype(float)
    v = data * (vdiv / 25.0) - ofst
    t = np.arange(len(v)) / sara - tdiv * 7
    print(f"[uart] {len(v)} samples @ {sara/1e6:.1f} MS/s, min {v.min():.2f} V, max {v.max():.2f} V")
    out, thr = decode_uart(t, v, BAUD)
    print(f"[uart] decoded {len(out)} bytes at {BAUD} baud (threshold {thr:.2f} V):")
    print("-" * 60)
    print(bytes(out).decode("ascii", errors="replace"))
    print("-" * 60)
    np.save(os.path.join(os.path.dirname(__file__), "uart_capture.npy"), np.vstack([t, v]))
    s.write("TRMD AUTO")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "idn"
    if mode == "idn":
        cmd_idn()
    elif mode == "clock":
        cmd_clock()
    elif mode == "uart":
        cmd_uart(int(sys.argv[2]) if len(sys.argv) > 2 else 60)
    else:
        print(__doc__)
