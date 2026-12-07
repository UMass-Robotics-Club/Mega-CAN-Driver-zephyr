#!/usr/bin/env python3
"""
Leg range sweep over Ethernet: host (laptop / Pi / Jetson) -> Mega-CAN -> Robstride.

The UDP twin of the `motortest` full-range move (BRINGUP_SESSION_NOTES 12-02 21:48),
with the fix that log asked for: the move ends with a ramp to standstill at the
centre before the motor is switched off.

    1. arm (all-OFF packets), read the motor's current position
    2. smooth ramp from there to the centre of the soft range
    3. sine sweep around the centre (whole cycles, amplitude faded in and out)
    4. hold at the centre until the speed is ~0, then OFF

Soft range default = the leg on slot 2 (can2, header CAN3), measured 2026-12-02:
closed stop 2.457, open stop 4.309 rad; soft limits 2.56..4.21 (also clamped in the
gateway's joint_limits[]). Targets are clamped to the soft range here too; the test
aborts if the measured position leaves it by more than --margin after the ramp.

    python fake_board.py --host 127.0.0.1 --start-pos 2.46        # rehearsal
    python range_test.py --board 127.0.0.1
    python range_test.py                       # real board, slot 2, 60 % of range
    python range_test.py --frac 0.9 --freq 0.2 --kp 10

Exit code 0 = passed, 1 = stopped by a safety check, 2 = no/invalid answer.
"""

import argparse
import csv
import math
import socket
import sys
import time

import protocol as p

LEG_LO, LEG_HI = 2.56, 4.21      # soft limits, rad (slot 2 leg, measured 2026-12-02)
HARD_KP_LIMIT = 40.0
MAX_SPEED = 1.5                  # rad/s peak sine speed, refused above unless --allow-fast
ARM_S = 0.5
FADE_S = 2.0                     # sine amplitude fade in / out
SETTLE_SPEED = 0.05              # rad/s: "standing still"
LOSS_ABORT = 0.25


def smoothstep(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--port", type=int, default=p.BOARD_PORT)
    ap.add_argument("--motor", type=int, default=2, help="motor slot (default 2 = the leg)")
    ap.add_argument("--lo", type=float, default=LEG_LO, help="soft lower limit, rad")
    ap.add_argument("--hi", type=float, default=LEG_HI, help="soft upper limit, rad")
    ap.add_argument("--margin", type=float, default=0.06,
                    help="abort if position leaves [lo-margin, hi+margin] after the ramp")
    ap.add_argument("--frac", type=float, default=0.6,
                    help="sweep amplitude as a fraction of the half-range (0..1)")
    ap.add_argument("--freq", type=float, default=0.25, help="sine frequency, Hz")
    ap.add_argument("--cycles", type=int, default=2, help="whole sine cycles (use 2+: the 2 s fade in/out eats a short sweep)")
    ap.add_argument("--ramp", type=float, default=3.0, help="ramp to centre, s")
    ap.add_argument("--kp", type=float, default=10.0)
    ap.add_argument("--kd", type=float, default=1.0)
    ap.add_argument("--rate", type=float, default=200.0, help="command packets per second")
    ap.add_argument("--csv", help="log every state packet to this CSV file")
    ap.add_argument("--allow-fast", action="store_true", help="lift the speed/kp caps")
    args = ap.parse_args()

    m = args.motor
    if not 0 <= m < p.NUM_MOTORS:
        sys.exit(f"motor slot must be 0..{p.NUM_MOTORS - 1}")
    if not args.lo < args.hi:
        sys.exit("--lo must be below --hi")
    if not 0.0 <= args.frac <= 1.0:
        sys.exit("--frac must be 0..1")
    centre = 0.5 * (args.lo + args.hi)
    amp = args.frac * 0.5 * (args.hi - args.lo)
    peak_speed = amp * 2 * math.pi * args.freq
    if not args.allow_fast and (peak_speed > MAX_SPEED or not 0 <= args.kp <= HARD_KP_LIMIT):
        sys.exit(f"peak speed {peak_speed:.2f} rad/s > {MAX_SPEED} or kp > {HARD_KP_LIMIT}: "
                 "lower --frac/--freq/--kp or pass --allow-fast")
    sweep_s = args.cycles / args.freq

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.02)
    board = (args.board, args.port)
    st = {"seq": 0, "last": None, "sent": 0, "lost": 0, "recent": []}
    t0 = time.monotonic()
    log = None
    if args.csv:
        f = open(args.csv, "w", newline="")
        log = csv.writer(f)
        log.writerow(["t", "phase", "want", "pos", "vel", "torque", "temp", "status", "faults"])

    def send(cmds):
        st["seq"] += 1
        sock.sendto(p.pack_command(st["seq"], int((time.monotonic() - t0) * 1e6), cmds), board)
        st["sent"] += 1
        try:
            data, _ = sock.recvfrom(2048)
            s = p.unpack_state(data)
            st["last"] = s
            st["recent"].append(0)
            return s
        except (socket.timeout, ValueError, ConnectionResetError, OSError):
            st["lost"] += 1
            st["recent"].append(1)
            return None
        finally:
            st["recent"] = st["recent"][-int(args.rate):]

    def all_off():
        return [p.MotorCommand() for _ in range(p.NUM_MOTORS)]

    def stop(code, why):
        s = None
        for _ in range(5):
            s = send(all_off()) or s
            time.sleep(0.01)
        print(f"STOP ({why}); all motors commanded OFF")
        for line in (p.fault_report(s) if s else []):
            print("  " + line)
        sys.exit(code)

    print(f"board {board[0]}:{board[1]}  slot {m}  soft range {args.lo:.3f}..{args.hi:.3f} rad  "
          f"centre {centre:.3f}  sweep +-{amp:.3f} rad at {args.freq} Hz x{args.cycles} "
          f"(peak {peak_speed:.2f} rad/s)  kp {args.kp} kd {args.kd}")

    period = 1.0 / args.rate
    stats = {"min": math.inf, "max": -math.inf, "wmin": math.inf, "wmax": -math.inf,
             "tau": 0.0, "err": 0.0, "temp": 0.0}

    try:
        # 1. arm
        nxt = time.monotonic()
        answered = 0
        while time.monotonic() - t0 < ARM_S:
            if send(all_off()) is not None:
                answered += 1
            nxt += period
            time.sleep(max(0.0, nxt - time.monotonic()))
        if answered == 0:
            print("no valid state packet from the board (cable, host IP 192.168.10.1/24, board app?)")
            sys.exit(2)
        ms = st["last"].motors[m]
        print(f"  slot {m}: status={ms.status} bus=can{ms.bus} id=0x{ms.can_id:02x} "
              f"pos={ms.position:+.3f} rad temp={ms.temperature_c:.1f} C faults={p.fault_text(ms.faults)}")
        if ms.status == p.MOTOR_NO_REPLY:
            stop(1, f"slot {m} (can{ms.bus}) is not answering on CAN")
        start = ms.position
        if not (args.lo - 0.2 <= start <= args.hi + 0.2):
            stop(1, f"start position {start:+.3f} is far outside the soft range: wrong slot, "
                    "or the encoder zero moved; not moving")

        # 2-4. ramp, sweep, settle
        t_move = time.monotonic()
        nxt = t_move
        last_print = -1.0
        settle_since = None
        while True:
            t = time.monotonic() - t_move
            if t < args.ramp:
                phase = "ramp"
                want = start + (centre - start) * smoothstep(t / args.ramp)
            elif t < args.ramp + sweep_s:
                phase = "sweep"
                ts = t - args.ramp
                env = min(smoothstep(ts / FADE_S), smoothstep((sweep_s - ts) / FADE_S))
                want = centre + env * amp * math.sin(2 * math.pi * args.freq * ts)
            else:
                phase = "settle"
                want = centre
            want = min(args.hi, max(args.lo, want))

            cmds = all_off()
            cmds[m] = p.MotorCommand(mode=p.MODE_RUN, p_des=want, kp=args.kp, kd=args.kd)
            s = send(cmds)
            if s is not None:
                ms = s.motors[m]
                if log:
                    log.writerow([f"{t:.4f}", phase, f"{want:.4f}", f"{ms.position:.4f}",
                                  f"{ms.velocity:.4f}", f"{ms.torque:.3f}",
                                  f"{ms.temperature_c:.1f}", ms.status, ms.faults])
                if s.flags & p.FLAG_WATCHDOG_TRIPPED:
                    stop(1, "board reports watchdog trip")
                if ms.status in (p.MOTOR_FAULT, p.MOTOR_NO_REPLY):
                    stop(1, f"slot {m} status={ms.status} faults={p.fault_text(ms.faults)}")
                if phase != "ramp":
                    if not (args.lo - args.margin <= ms.position <= args.hi + args.margin):
                        stop(1, f"position {ms.position:+.3f} left the soft range")
                    stats["err"] = max(stats["err"], abs(ms.position - want))
                if phase == "sweep":
                    stats["min"] = min(stats["min"], ms.position)
                    stats["max"] = max(stats["max"], ms.position)
                    stats["wmin"] = min(stats["wmin"], want)
                    stats["wmax"] = max(stats["wmax"], want)
                stats["tau"] = max(stats["tau"], abs(ms.torque))
                stats["temp"] = max(stats["temp"], ms.temperature_c)
                if t - last_print >= 1.0:
                    last_print = t
                    print(f"  t={t:5.1f}s {phase:6s} want {want:+.3f} pos {ms.position:+.3f} "
                          f"vel {ms.velocity:+.2f} tau {ms.torque:+.2f} T {ms.temperature_c:.0f}C")
                if phase == "settle":
                    if abs(ms.velocity) < SETTLE_SPEED and abs(ms.position - centre) < 0.05:
                        settle_since = settle_since or t
                        if t - settle_since > 0.3:
                            break
                    else:
                        settle_since = None
                    if t > args.ramp + sweep_s + 3.0:
                        print("  note: did not fully settle within 3 s; switching off anyway")
                        break
            if len(st["recent"]) >= 20 and sum(st["recent"]) / len(st["recent"]) > LOSS_ABORT:
                stop(1, "packet loss over 25% in the last second")
            nxt += period
            time.sleep(max(0.0, nxt - time.monotonic()))
    except KeyboardInterrupt:
        stop(1, "Ctrl-C")

    final = st["last"].motors[m]
    for _ in range(5):
        send(all_off())
        time.sleep(0.01)
    print(f"done: swept {stats['min']:+.3f}..{stats['max']:+.3f} rad "
          f"(commanded {stats['wmin']:+.3f}..{stats['wmax']:+.3f}), worst tracking error "
          f"{stats['err']:.3f} rad, peak |torque| {stats['tau']:.2f} Nm, max temp "
          f"{stats['temp']:.0f} C, {st['sent']} packets / {st['lost']} lost")
    print(f"switched OFF at pos {final.position:+.3f} vel {final.velocity:+.3f}")
    sys.exit(0)


if __name__ == "__main__":
    main()
