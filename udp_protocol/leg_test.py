#!/usr/bin/env python3
"""
Gentle, safe bench test for the Jetson -> Mega-CAN -> Robstride path.

Arms the board, reads each selected motor's CURRENT position, then moves it in a slow
sine around that position with the amplitude ramped up from zero. Defaults are
deliberately small (0.2 rad, kp 5, kd 1). Other motors stay off. Any fault, silent
motor, watchdog trip or heavy packet loss stops the test and sends OFF.

    python leg_test.py --board 127.0.0.1                 # against fake_board.py
    python leg_test.py --motor 0                         # real board, motor slot 0
    python leg_test.py --motor 0 --amp 0.5 --kp 10 --seconds 12

Motor slot N is the board's slot N (see udp_protocol/README.md). Exit code 0 = passed,
1 = stopped by a safety check, 2 = no/invalid answer from the board.
"""

import argparse
import math
import socket
import sys
import time

import protocol as p

HARD_AMP_LIMIT = 1.0     # rad; refused above this unless --allow-big
HARD_KP_LIMIT = 40.0     # refused above this unless --allow-big
RAMP_S = 2.0             # amplitude ramps from 0 to --amp over this long
ARM_S = 0.5              # all-off packets first (arms the board)
LOSS_ABORT = 0.25        # abort if more than this fraction of the last second was lost


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--port", type=int, default=p.BOARD_PORT)
    ap.add_argument("--motor", type=int, action="append",
                    help="motor slot 0..3 (repeat for several); default: slot 0")
    ap.add_argument("--amp", type=float, default=0.2, help="sine amplitude, rad")
    ap.add_argument("--freq", type=float, default=0.25, help="sine frequency, Hz")
    ap.add_argument("--kp", type=float, default=5.0)
    ap.add_argument("--kd", type=float, default=1.0)
    ap.add_argument("--seconds", type=float, default=8.0, help="time in motion")
    ap.add_argument("--rate", type=float, default=200.0, help="command packets per second")
    ap.add_argument("--allow-big", action="store_true", help="lift the amp/kp safety caps")
    args = ap.parse_args()

    motors = sorted(set(args.motor if args.motor else [0]))
    if any(m < 0 or m >= p.NUM_MOTORS for m in motors):
        sys.exit(f"motor slots must be 0..{p.NUM_MOTORS - 1}")
    if not args.allow_big and (abs(args.amp) > HARD_AMP_LIMIT or not 0 <= args.kp <= HARD_KP_LIMIT):
        sys.exit(f"refusing amp>{HARD_AMP_LIMIT} rad or kp>{HARD_KP_LIMIT} without --allow-big")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.02)
    board = (args.board, args.port)
    state = {"seq": 0, "last": None, "sent": 0, "lost": 0, "recent": []}
    t0 = time.monotonic()

    def send(cmds):
        state["seq"] += 1
        sock.sendto(p.pack_command(state["seq"], int((time.monotonic() - t0) * 1e6), cmds), board)
        state["sent"] += 1
        try:
            data, _ = sock.recvfrom(2048)
            s = p.unpack_state(data)
            state["last"] = s
            state["recent"].append(0)
            return s
        except (socket.timeout, ValueError, ConnectionResetError, OSError):
            state["lost"] += 1
            state["recent"].append(1)
            return None
        finally:
            state["recent"] = state["recent"][-int(args.rate):]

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

    period = 1.0 / args.rate
    print(f"board {board[0]}:{board[1]}  motors {motors}  amp {args.amp} rad  "
          f"{args.freq} Hz  kp {args.kp}  kd {args.kd}")

    try:
        # 1. arm: all OFF, and require the board to answer
        next_tick = time.monotonic()
        answered = 0
        while time.monotonic() - t0 < ARM_S:
            if send(all_off()) is not None:
                answered += 1
            next_tick += period
            time.sleep(max(0.0, next_tick - time.monotonic()))
        if answered == 0:
            print("no valid state packet from the board (check cable, IP 192.168.10.1/24, board app)")
            sys.exit(2)
        s = state["last"]
        if s.flags & p.FLAG_WATCHDOG_TRIPPED:
            print("note: board reports a watchdog trip (cleared by the all-OFF arming packets)")
        for m in motors:
            ms = s.motors[m]
            print(f"  slot {m}: status={ms.status} bus=can{ms.bus} id=0x{ms.can_id:02x} "
                  f"pos={ms.position:+.3f} rad temp={ms.temperature_c:.1f} C faults={p.fault_text(ms.faults)}")
            if ms.status == p.MOTOR_NO_REPLY:
                stop(1, f"slot {m} (can{ms.bus}) is not answering on CAN")
        centre = {m: s.motors[m].position for m in motors}

        # 2. move
        t_move = time.monotonic()
        next_tick = time.monotonic()
        worst_err = {m: 0.0 for m in motors}
        last_print = 0.0
        while True:
            t = time.monotonic() - t_move
            if t > args.seconds:
                break
            ramp = min(1.0, t / RAMP_S)
            cmds = all_off()
            want = {}
            for m in motors:
                want[m] = centre[m] + ramp * args.amp * math.sin(2 * math.pi * args.freq * t)
                cmds[m] = p.MotorCommand(mode=p.MODE_RUN, p_des=want[m], kp=args.kp, kd=args.kd)
            s = send(cmds)
            if s is not None:
                if s.flags & p.FLAG_WATCHDOG_TRIPPED:
                    stop(1, "board reports watchdog trip")
                for m in motors:
                    ms = s.motors[m]
                    if ms.status in (p.MOTOR_FAULT, p.MOTOR_NO_REPLY):
                        stop(1, f"slot {m} status={ms.status} faults={p.fault_text(ms.faults)}")
                    worst_err[m] = max(worst_err[m], abs(ms.position - want[m]))
                if t - last_print >= 1.0:
                    last_print = t
                    print("  t=%4.1fs " % t + "  ".join(
                        f"m{m}: pos {s.motors[m].position:+.3f} want {want[m]:+.3f} "
                        f"tau {s.motors[m].torque:+.2f} T {s.motors[m].temperature_c:.0f}C"
                        for m in motors))
            if len(state["recent"]) >= 20 and sum(state["recent"]) / len(state["recent"]) > LOSS_ABORT:
                stop(1, "packet loss over 25% in the last second")
            next_tick += period
            time.sleep(max(0.0, next_tick - time.monotonic()))
    except KeyboardInterrupt:
        stop(1, "Ctrl-C")

    for _ in range(5):
        send(all_off())
        time.sleep(0.01)
    print(f"done: {state['sent']} packets, {state['lost']} lost; worst position error "
          + ", ".join(f"slot {m} {worst_err[m]:.3f} rad" for m in motors))
    print("motors left OFF")
    sys.exit(0)


if __name__ == "__main__":
    main()
