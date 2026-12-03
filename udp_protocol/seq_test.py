#!/usr/bin/env python3
"""
Sequence-numbered UDP echo test with a per-packet log, for the ethtest firmware (port 7).

Every packet carries a sequence number, a send timestamp and a seeded pseudo-random payload,
so each reply is matched by number (not by order) and its bytes are checked exactly.
Every event is written to a CSV log; a summary is printed at the end.

    python seq_test.py --mode stopwait --count 500            # one packet in flight at a time
    python seq_test.py --mode paced --rate 100 --count 2000   # fixed rate, receiver in a thread
    python seq_test.py --mode paced --rate 500 --size 1472

Log: bench/logs/seqtest_<mode>_<rate>_<size>_<time>.csv with one row per sent packet:
seq, t_send_s, status (ok / missing / corrupt), n_replies (2+ = duplicate), rtt_ms (first reply),
bad_bytes, first_bad_offset. A second file *_events.csv records every received datagram in
arrival order (seq, arrival time, length, ok), which shows exactly when duplicates and gaps occur.
"""

import argparse
import csv
import os
import random
import socket
import statistics
import struct
import threading
import time
from pathlib import Path

HDR = struct.Struct("<IQ")  # seq, t_send_ns


def payload(seq, size):
    rnd = random.Random(seq * 2654435761 & 0xFFFFFFFF)
    return bytes(rnd.getrandbits(8) for _ in range(size - HDR.size))


def check(data, size):
    """-> (seq, t_send_ns, bad_bytes, first_bad_offset) or None if the header is unusable."""
    if len(data) < HDR.size:
        return None
    seq, tns = HDR.unpack_from(data)
    want = payload(seq, size)
    got = data[HDR.size:]
    bad = sum(1 for a, b in zip(got, want) if a != b) + abs(len(got) - len(want))
    first = next((i + HDR.size for i, (a, b) in enumerate(zip(got, want)) if a != b), -1)
    if first == -1 and len(got) != len(want):
        first = HDR.size + min(len(got), len(want))
    return seq, tns, bad, first


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default="192.168.10.2")
    ap.add_argument("--port", type=int, default=7)
    ap.add_argument("--mode", choices=["stopwait", "paced"], default="stopwait")
    ap.add_argument("--rate", type=float, default=100.0, help="packets/s in paced mode")
    ap.add_argument("--count", type=int, default=500)
    ap.add_argument("--size", type=int, default=512, help="UDP payload bytes (16..1472)")
    ap.add_argument("--timeout", type=float, default=0.5, help="stop-and-wait reply timeout, s")
    ap.add_argument("--drain", type=float, default=1.0, help="paced: wait after the last send, s")
    args = ap.parse_args()
    size = max(HDR.size + 4, min(args.size, 1472))

    logdir = Path(__file__).resolve().parent.parent / "bench" / "logs"
    logdir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = logdir / f"seqtest_{args.mode}_{int(args.rate) if args.mode == 'paced' else 0}_{size}_{stamp}"

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    dest = (args.board, args.port)
    t0 = time.perf_counter_ns()
    sent_at = {}
    replies = {}      # seq -> list of (arrival_ns, bad, first_bad)
    events = []       # (arrival_s, seq, length, bad)
    lock = threading.Lock()
    stop = threading.Event()

    def record(data, arr):
        c = check(data, size)
        with lock:
            if c is None:
                events.append(((arr - t0) / 1e9, -1, len(data), -1))
                return
            seq, _, bad, first = c
            replies.setdefault(seq, []).append((arr, bad, first))
            events.append(((arr - t0) / 1e9, seq, len(data), bad))

    def send(seq):
        now = time.perf_counter_ns()
        sent_at[seq] = now
        sock.sendto(HDR.pack(seq, now) + payload(seq, size), dest)

    if args.mode == "stopwait":
        sock.settimeout(args.timeout)
        for seq in range(args.count):
            send(seq)
            deadline = time.perf_counter() + args.timeout
            while time.perf_counter() < deadline:
                try:
                    data, _ = sock.recvfrom(4096)
                except (socket.timeout, ConnectionResetError, OSError):
                    break
                record(data, time.perf_counter_ns())
                if replies.get(seq):
                    break
        # catch late duplicates
        sock.settimeout(0.2)
        end = time.perf_counter() + args.drain
        while time.perf_counter() < end:
            try:
                data, _ = sock.recvfrom(4096)
                record(data, time.perf_counter_ns())
            except (socket.timeout, ConnectionResetError, OSError):
                pass
    else:
        sock.settimeout(0.1)

        def rx():
            while not stop.is_set():
                try:
                    data, _ = sock.recvfrom(4096)
                except (socket.timeout, ConnectionResetError, OSError):
                    continue
                record(data, time.perf_counter_ns())

        th = threading.Thread(target=rx, daemon=True)
        th.start()
        period = 1.0 / args.rate
        nxt = time.perf_counter()
        for seq in range(args.count):
            send(seq)
            nxt += period
            while True:  # busy-wait the last ms for accurate pacing on Windows
                d = nxt - time.perf_counter()
                if d <= 0:
                    break
                time.sleep(d - 0.001 if d > 0.002 else 0)
        time.sleep(args.drain)
        stop.set()
        th.join()

    ok = missing = corrupt = dup_pkts = dup_extra = 0
    rtts = []
    with open(f"{base}.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["seq", "t_send_s", "status", "n_replies", "rtt_ms", "bad_bytes", "first_bad_offset"])
        for seq in range(args.count):
            r = replies.get(seq, [])
            ts = (sent_at[seq] - t0) / 1e9
            if not r:
                missing += 1
                w.writerow([seq, f"{ts:.6f}", "missing", 0, "", "", ""])
                continue
            arr, bad, first = r[0]
            rtt = (arr - sent_at[seq]) / 1e6
            if len(r) > 1:
                dup_pkts += 1
                dup_extra += len(r) - 1
            if any(x[1] for x in r):
                corrupt += 1
                status = "corrupt"
            else:
                ok += 1
                status = "ok"
                rtts.append(rtt)
            w.writerow([seq, f"{ts:.6f}", status, len(r), f"{rtt:.3f}", bad, first])
    with open(f"{base}_events.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_arrival_s", "seq", "length", "bad_bytes"])
        for e in sorted(events):
            w.writerow([f"{e[0]:.6f}", e[1], e[2], e[3]])

    dup_seqs = sorted(s for s, r in replies.items() if len(r) > 1)
    gaps = [b - a for a, b in zip(dup_seqs, dup_seqs[1:])]
    print(f"mode {args.mode}{' @ %g pkt/s' % args.rate if args.mode == 'paced' else ''}, "
          f"{args.count} x {size} B to {args.board}:{args.port}")
    print(f"  ok {ok}   missing {missing}   corrupt {corrupt}   "
          f"duplicated {dup_pkts} packets (+{dup_extra} extra replies)")
    if rtts:
        q = sorted(rtts)
        print(f"  rtt ms (ok): min {q[0]:.3f}  median {statistics.median(q):.3f}  "
              f"p99 {q[min(len(q) - 1, int(0.99 * len(q)))]:.3f}  max {q[-1]:.3f}")
    if dup_seqs:
        print(f"  duplicated seqs (first 20): {dup_seqs[:20]}")
        if gaps:
            print(f"  spacing between duplicates: {sorted(set(gaps))[:10]}")
    miss = [s for s in range(args.count) if s not in replies]
    if miss:
        print(f"  first missing seqs: {miss[:20]}")
    print(f"  log: {base}.csv  (+ _events.csv)")
    return 0 if (missing == 0 and corrupt == 0 and dup_pkts == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
