#!/usr/bin/env python3
"""
Gigabit Ethernet link test for the Mega-CAN board (192.168.10.2).

Run it against the bench firmware `ethtest/` (UDP echo on port 7) or, with --protocol,
against the gateway `app/` (real command packets to port 5000, expects state packets).

    python link_test.py                 # ping + echo at several sizes + burst, board 192.168.10.2
    python link_test.py --selftest      # test the tester against a local echo (no board needed)
    python link_test.py --protocol      # 500 Hz command/state exchange against the gateway app

Before using a real board: set the PC's Ethernet adapter to 192.168.10.1/24 (no gateway).
Pass criteria: 0 lost packets, payloads intact, p99 round trip under 2 ms (5 ms for --protocol,
where Windows timer jitter adds to the 500 Hz pacing). Also look at the
board's UART shell: `net stats` CRC errors must stay 0 after this test.
Exit code 0 = all passed, 1 = a check failed, 2 = no answer from the board at all.
"""

import argparse
import os
import platform
import socket
import statistics
import subprocess
import sys
import threading
import time

import protocol as p

SIZES = [64, 512, 1472]       # 1472 = largest UDP payload in a 1500-byte MTU
ECHO_COUNT = 1000
P99_LIMIT_MS = 2.0


def ping(host, count=20):
    flag = "-n" if platform.system() == "Windows" else "-c"
    try:
        out = subprocess.run(["ping", flag, str(count), host], capture_output=True, text=True,
                             timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"ping could not run: {e}"
    ok = ("TTL=" in out) or ("ttl=" in out)
    lost = "100% loss" in out or "100.0% packet loss" in out or "(100%" in out
    line = next((l.strip() for l in out.splitlines() if "oss" in l and "%" in l), "")
    return ok and not lost, line or out.strip()[-120:]


def echo_test(host, port, size, count):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.5)
    rtts, lost, corrupt = [], 0, 0
    for i in range(count):
        payload = os.urandom(size)
        t = time.perf_counter()
        s.sendto(payload, (host, port))
        try:
            data, _ = s.recvfrom(2048)
        except (socket.timeout, ConnectionResetError, OSError):
            lost += 1
            continue
        rtts.append((time.perf_counter() - t) * 1e3)
        if data != payload:
            corrupt += 1
    s.close()
    return rtts, lost, corrupt


def burst_test(host, port, size=1472, n=2000):
    """Send n datagrams back to back, count how many come back (receive while sending)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.3)
    got = [0]
    done = threading.Event()

    def rx():
        while not done.is_set():
            try:
                s.recvfrom(2048)
                got[0] += 1
            except (socket.timeout, ConnectionResetError, OSError):
                pass

    th = threading.Thread(target=rx, daemon=True)
    th.start()
    payload = os.urandom(size)
    t = time.perf_counter()
    for _ in range(n):
        s.sendto(payload, (host, port))
        time.sleep(0.0002)      # ~5000 pkt/s offered; the board must keep up or drop
    dt = time.perf_counter() - t
    time.sleep(0.5)
    done.set()
    th.join()
    s.close()
    return n, got[0], n * size * 8 / dt / 1e6


def protocol_test(host, port, seconds=5.0, rate=500.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.02)
    off = [p.MotorCommand() for _ in range(p.NUM_MOTORS)]
    rtts, lost, seq = [], 0, 0
    t0 = time.monotonic()
    nxt = t0
    while time.monotonic() - t0 < seconds:
        seq += 1
        t = time.perf_counter()
        s.sendto(p.pack_command(seq, int((time.monotonic() - t0) * 1e6), off), (host, port))
        try:
            data, _ = s.recvfrom(2048)
            p.unpack_state(data)
            rtts.append((time.perf_counter() - t) * 1e3)
        except (socket.timeout, ValueError, ConnectionResetError, OSError):
            lost += 1
        nxt += 1.0 / rate
        time.sleep(max(0.0, nxt - time.monotonic()))
    return rtts, lost, seq


def pct(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))] if v else float("nan")


def summarize(name, rtts, lost, corrupt=0, p99_limit=P99_LIMIT_MS):
    total = len(rtts) + lost
    p99 = pct(rtts, 0.99)
    ok = lost == 0 and corrupt == 0 and p99 <= p99_limit
    print(f"  {name:<14} sent {total:5d}  lost {lost:4d}  corrupt {corrupt:3d}  "
          f"rtt ms min/med/p99/max = {min(rtts, default=float('nan')):.2f}/"
          f"{statistics.median(rtts) if rtts else float('nan'):.2f}/{p99:.2f}/"
          f"{max(rtts, default=float('nan')):.2f}   {'PASS' if ok else 'FAIL'}")
    return ok


def start_local_echo():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]

    def run():
        while True:
            data, addr = s.recvfrom(2048)
            s.sendto(data, addr)

    threading.Thread(target=run, daemon=True).start()
    return port


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--port", type=int, default=7, help="echo port (ethtest); gateway uses 5000")
    ap.add_argument("--count", type=int, default=ECHO_COUNT)
    ap.add_argument("--protocol", action="store_true", help="test the gateway app on port 5000")
    ap.add_argument("--selftest", action="store_true", help="use a local echo, no board")
    ap.add_argument("--no-ping", action="store_true")
    args = ap.parse_args()

    results = []
    if args.protocol:
        print(f"gateway protocol test: {args.board}:{p.BOARD_PORT}, 500 Hz for 5 s")
        rtts, lost, sent = protocol_test(args.board, p.BOARD_PORT)
        if not rtts:
            print("no state packets received (gateway app not running, wrong IP, or no link)")
            sys.exit(2)
        results.append(summarize("cmd/state", rtts, lost, p99_limit=5.0))
    else:
        host, port = args.board, args.port
        if args.selftest:
            host, port = "127.0.0.1", start_local_echo()
            print(f"selftest against a local echo on 127.0.0.1:{port}")
        else:
            print(f"link test: {host} (UDP echo port {port})")
            if not args.no_ping:
                ok, line = ping(host)
                print(f"  ping           {line}   {'PASS' if ok else 'FAIL'}")
                results.append(ok)
        first_rtts, first_lost, _ = echo_test(host, port, 64, 5)
        if not first_rtts:
            print("no echo from the board (no link, wrong IP, or ethtest not running)")
            sys.exit(2)
        for size in SIZES:
            rtts, lost, corrupt = echo_test(host, port, size, args.count)
            results.append(summarize(f"echo {size} B", rtts, lost, corrupt))
        n, got, mbps = burst_test(host, port)
        ok = got == n
        print(f"  burst 1472 B   sent {n}  echoed {got}  offered {mbps:.0f} Mbit/s   "
              f"{'PASS' if ok else 'FAIL (board dropped under load; note it, not always a fault)'}")
        results.append(ok)

    print("RESULT:", "ALL PASS" if all(results) else "FAILED")
    print("Now check the board shell: `net stats` CRC/error counters should still be 0.")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
