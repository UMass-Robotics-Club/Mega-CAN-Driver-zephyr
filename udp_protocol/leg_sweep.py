#!/usr/bin/env python3
"""
Large leg sweep, near-closed <-> near-open, over the real UDP protocol (run on the robot
computer: the Pi now, the Jetson later). Bench leg on motor slot 2 (can2), range recorded
2026-12-02: closed 2.457, open 4.309 rad; gateway soft limits 2.56..4.21.

    python3 leg_sweep.py                 # 3 cycles, 2.75 <-> 4.02 rad at 0.3 Hz, kp 15 kd 1.5
    python3 leg_sweep.py --cycles 6      # longer, e.g. for a video
    python3 leg_sweep.py --lo 2.9 --hi 3.9 --hz 0.25

Sequence: arm (all OFF) -> ramp from the current position to the centre (2 s) -> sine between
lo and hi with 1 s fade-in and a fade-out over the last cycle -> 1 s hold at the centre -> OFF.
Aborts (sends OFF) on: motor fault or no reply, board watchdog trip, >25 % packet loss in the
last second, a measured position outside [HARD_LO, HARD_HI], or Ctrl-C.
"""

import argparse
import math
import socket
import sys
import time

import protocol as p

SLOT = 2
LIM_LO, LIM_HI = 2.60, 4.15     # sweep targets must stay inside these (gateway clamps at 2.56/4.21)
HARD_LO, HARD_HI = 2.50, 4.27   # measured position outside these -> abort
RATE = 200.0                     # command packets per second


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--lo", type=float, default=2.75)
    ap.add_argument("--hi", type=float, default=4.02)
    ap.add_argument("--hz", type=float, default=0.3)
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--kp", type=float, default=15.0)
    ap.add_argument("--kd", type=float, default=1.5)
    args = ap.parse_args()

    if not (LIM_LO <= args.lo < args.hi <= LIM_HI):
        sys.exit(f"lo/hi must satisfy {LIM_LO} <= lo < hi <= {LIM_HI}")
    if args.kp > 25 or args.hz > 0.5:
        sys.exit("refusing kp > 25 or hz > 0.5 in this bench script")

    centre = (args.lo + args.hi) / 2
    amp = (args.hi - args.lo) / 2
    t_sine = args.cycles / args.hz
    fade = 1.0 / args.hz

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.02)
    board = (args.board, p.BOARD_PORT)
    st = {"seq": 0, "recent": [], "sent": 0, "lost": 0}
    t0 = time.monotonic()

    def send(cmds):
        st["seq"] += 1
        sock.sendto(p.pack_command(st["seq"], int((time.monotonic() - t0) * 1e6), cmds), board)
        st["sent"] += 1
        try:
            data, _ = sock.recvfrom(2048)
            s = p.unpack_state(data)
            st["recent"] = (st["recent"] + [0])[-int(RATE):]
            return s
        except (socket.timeout, ValueError, OSError):
            st["lost"] += 1
            st["recent"] = (st["recent"] + [1])[-int(RATE):]
            return None

    off = [p.MotorCommand() for _ in range(p.NUM_MOTORS)]

    def stop(code, why):
        s = None
        for _ in range(10):
            s = send(off) or s
            time.sleep(0.01)
        print(f"STOP: {why} -> motors OFF")
        for line in (p.fault_report(s) if s else []):
            print("  " + line)
        sys.exit(code)

    def tick(target, s_check):
        cmds = [p.MotorCommand() for _ in range(p.NUM_MOTORS)]
        cmds[SLOT] = p.MotorCommand(mode=p.MODE_RUN, p_des=min(max(target, LIM_LO), LIM_HI),
                                    kp=args.kp, kd=args.kd)
        s = send(cmds)
        if s is not None and s_check:
            m = s.motors[SLOT]
            if s.flags & p.FLAG_WATCHDOG_TRIPPED:
                stop(1, "board watchdog tripped")
            if m.status in (p.MOTOR_FAULT, p.MOTOR_NO_REPLY):
                stop(1, f"motor status {m.status} faults {p.fault_text(m.faults)}")
            if not HARD_LO <= m.position <= HARD_HI:
                stop(1, f"position {m.position:+.3f} outside {HARD_LO}..{HARD_HI}")
        if len(st["recent"]) >= 50 and sum(st["recent"]) / len(st["recent"]) > 0.25:
            stop(1, "packet loss over 25 %")
        return s

    print(f"sweep {args.lo:.2f} <-> {args.hi:.2f} rad ({math.degrees(amp):.0f} deg each side of "
          f"{centre:.3f}), {args.hz} Hz x {args.cycles}, kp {args.kp} kd {args.kd}")
    period = 1.0 / RATE
    try:
        # arm and read the start position
        s = None
        for _ in range(int(0.5 * RATE)):
            s = send(off) or s
            time.sleep(period)
        if s is None:
            sys.exit("no state packets from the board (cable, IP, gateway running?)")
        m = s.motors[SLOT]
        if m.status == p.MOTOR_NO_REPLY:
            stop(1, "motor not answering (powered before the gateway booted? tap SW1)")
        start = m.position
        print(f"start position {start:+.3f} rad, temp {m.temperature_c:.0f} C")

        phases = [("ramp", 2.0), ("sweep", t_sine), ("hold", 1.0)]
        nxt = time.monotonic()
        peak_tau = lo_seen = hi_seen = None
        last_print = -1.0
        for name, dur in phases:
            ts = time.monotonic()
            while (t := time.monotonic() - ts) < dur:
                if name == "ramp":
                    target = start + (centre - start) * (t / dur)
                elif name == "sweep":
                    env = min(1.0, t / 1.0, max(0.0, (dur - t) / fade))
                    target = centre + env * amp * math.sin(2 * math.pi * args.hz * t)
                else:
                    target = centre
                s = tick(target, name != "ramp")
                if s is not None:
                    m = s.motors[SLOT]
                    lo_seen = m.position if lo_seen is None else min(lo_seen, m.position)
                    hi_seen = m.position if hi_seen is None else max(hi_seen, m.position)
                    peak_tau = abs(m.torque) if peak_tau is None else max(peak_tau, abs(m.torque))
                    if time.monotonic() - last_print >= 0.5:
                        last_print = time.monotonic()
                        print(f"  {name:5s} want {target:+.3f}  pos {m.position:+.3f}  "
                              f"tau {m.torque:+.2f} Nm  {m.temperature_c:.0f} C")
                nxt += period
                time.sleep(max(0.0, nxt - time.monotonic()))
    except KeyboardInterrupt:
        stop(1, "Ctrl-C")

    for _ in range(10):
        send(off)
        time.sleep(0.01)
    print(f"done: swept {lo_seen:+.3f} .. {hi_seen:+.3f} rad, peak |torque| {peak_tau:.2f} Nm, "
          f"{st['sent']} packets, {st['lost']} lost; motors OFF")


if __name__ == "__main__":
    main()
