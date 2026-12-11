#!/usr/bin/env python3
"""
mit_console.py -- talk to mittest/ (or just watch any app) on the probe's UART, DTR asserted.

    python bench\\mit_console.py                     # watch 10 s
    python bench\\mit_console.py --keys p --seconds 3
    python bench\\mit_console.py --keys mY --seconds 3
    python bench\\mit_console.py --keys l --seconds 16 # (leg move: 'l' then 'Y' is sent by --keys lY)

Keys are sent one at a time, --gap seconds apart, after a short settle. Output is printed as it
arrives and also appended to bench\\logs\\mit_console.log with timestamps.
"""
import argparse
import os
import sys
import time

import serial

LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "mit_console.log")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM5")
    ap.add_argument("--keys", default="")
    ap.add_argument("--gap", type=float, default=0.5)
    ap.add_argument("--seconds", type=float, default=10.0, help="listen this long after the last key")
    a = ap.parse_args()

    end = time.monotonic() + 60          # COM5 may still be held by a previous run
    while True:
        try:
            s = serial.Serial(a.port, 115200, timeout=0.05)
            break
        except serial.SerialException:
            if time.monotonic() > end:
                raise
            time.sleep(0.5)
    s.dtr = True               # the Pi Debug Probe drops UART data without DTR
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} keys={a.keys!r}\n")

        def pump(t):
            end = time.monotonic() + t
            while time.monotonic() < end:
                d = s.read(4096)
                if d:
                    txt = d.decode("utf-8", "replace")
                    sys.stdout.write(txt)
                    sys.stdout.flush()
                    log.write(txt)

        pump(0.3)
        for k in a.keys:
            s.write(k.encode())
            pump(a.gap)
        pump(a.seconds)
    s.close()


if __name__ == "__main__":
    main()
