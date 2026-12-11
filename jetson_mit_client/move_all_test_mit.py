#!/usr/bin/env python3
"""
First-motion test: move every motor a tiny amount through the Mega-CAN board.

Runs on the Jetson (or any computer on the board's network). For each selected motor in turn,
and then all of them together, it reads the CURRENT position and swings +-amp rad around it in a
slow sine, with the amplitude ramped up from zero. Defaults are deliberately small: 0.05 rad
(about 3 degrees), 0.5 Hz, kp 5, kd 0.5. Motors that are not part of a phase stay OFF.

    python move_all_test.py --board 192.168.10.2
    python move_all_test.py --board 127.0.0.1 --port 5058 --yes     # against fake_board.py
    python move_all_test.py --motors 2 --amp 0.08 --kp 8            # one motor only

Before the first run on real hardware: motors powered, joints free to move a few degrees and
nothing in the way, hand near the power switch.

Stops (all motors OFF) on: any motor fault or silent motor, board watchdog trip, lost link,
tracking error above --max-err, winding temperature above 70 C, or Ctrl-C.
Exit code 0 = every motor moved and tracked, 1 = failed or stopped by a safety check,
2 = no answer from the board.
"""

import argparse
import math
import sys
import time

import protocol as p
from mega_can_client_mit import LinkLost, MegaCanClient, MegaCanError

HARD_AMP = 0.15       # rad, refused above this unless --allow-big
HARD_KP = 20.0        # refused above this unless --allow-big
MAX_TEMP_C = 70.0
RAMP_S = 1.0
RATE_HZ = 50.0        # policy-style step rate; the client thread keeps the board alive at 200 Hz


class Abort(Exception):
    pass


def run_phase(mc, slots, centre, a):
    """Sine of +-amp around centre[i] on the given slots; returns per-slot statistics."""
    st = {i: {"pmin": math.inf, "pmax": -math.inf, "err": 0.0, "tau": 0.0, "temp": 0.0}
          for i in slots}
    t0 = time.monotonic()
    nxt = t0
    while (t := time.monotonic() - t0) < a.seconds:
        env = min(1.0, t / RAMP_S)
        want = [centre[i] + (env * a.amp * math.sin(2 * math.pi * a.freq * t) if i in slots else 0.0)
                for i in range(p.NUM_MOTORS)]
        obs = mc.step(p_des=want, kp=a.kp, kd=a.kd, active=slots)
        for i in slots:
            s = st[i]
            s["pmin"] = min(s["pmin"], obs.position[i])
            s["pmax"] = max(s["pmax"], obs.position[i])
            s["err"] = max(s["err"], abs(obs.position[i] - want[i]))
            s["tau"] = max(s["tau"], abs(obs.torque[i]))
            s["temp"] = max(s["temp"], obs.temperature[i])
            if s["err"] > a.max_err:
                raise Abort(f"slot {i}: tracking error {s['err']:.3f} rad > {a.max_err:.2f} rad "
                            "(joint blocked, loaded, or gains too low?)")
            if obs.temperature[i] > MAX_TEMP_C:
                raise Abort(f"slot {i}: temperature {obs.temperature[i]:.0f} C")
        nxt += 1.0 / RATE_HZ
        time.sleep(max(0.0, nxt - time.monotonic()))
    return st


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--port", type=int, default=p.BOARD_PORT)
    ap.add_argument("--motors", default="0,1,2,3", help="comma-separated slots (default all)")
    ap.add_argument("--amp", type=float, default=0.05, help="sine amplitude, rad")
    ap.add_argument("--freq", type=float, default=0.5, help="sine frequency, Hz")
    ap.add_argument("--kp", type=float, default=5.0)
    ap.add_argument("--kd", type=float, default=0.5)
    ap.add_argument("--seconds", type=float, default=4.0, help="duration of each phase")
    ap.add_argument("--max-err", type=float, default=None,
                    help="abort above this tracking error, rad (default max(0.1, 3*amp))")
    ap.add_argument("--can-id", type=lambda x: int(x, 0), default=p.CAN_ID_DEFAULT,
                    help="motor CAN ID for every slot, e.g. 0x7F (default 0 = the board's default)")
    ap.add_argument("--yes", action="store_true", help="do not wait for Enter before moving")
    ap.add_argument("--allow-big", action="store_true", help="lift the amp/kp caps")
    a = ap.parse_args()

    slots = sorted({int(x) for x in a.motors.split(",") if x.strip() != ""})
    if not slots or any(not 0 <= i < p.NUM_MOTORS for i in slots):
        sys.exit(f"--motors must be slots 0..{p.NUM_MOTORS - 1}")
    if not a.allow_big and (abs(a.amp) > HARD_AMP or not 0 <= a.kp <= HARD_KP):
        sys.exit(f"refusing amp > {HARD_AMP} rad or kp > {HARD_KP} without --allow-big")
    if a.max_err is None:
        a.max_err = max(0.1, 3 * abs(a.amp))

    print(f"slots {slots}: +-{a.amp} rad ({math.degrees(a.amp):.1f} deg) at {a.freq} Hz, "
          f"kp {a.kp}, kd {a.kd}, {a.seconds:.0f} s per phase, abort above {a.max_err:.2f} rad error")
    if not a.yes:
        input("Motors will move. Keep clear, hand near the power switch. Press Enter to start "
              "(Ctrl-C to cancel): ")

    results = {}      # (phase name, slot) -> (stats, ok)
    try:
        with MegaCanClient(a.board, a.port, can_id=a.can_id, check_slots=slots) as mc:
            # wait for every selected motor to have answered at least once
            end = time.monotonic() + 1.5
            while True:
                obs = mc.observe()
                if all(obs.status[i] != p.MOTOR_NO_REPLY for i in slots) or time.monotonic() > end:
                    break
                time.sleep(0.05)
            print("motors before moving:")
            bad = []
            for i in slots:
                m = obs.state.motors[i]
                print(f"  slot {i}: status={obs.status[i]} bus=can{m.bus} id=0x{m.can_id:02x} "
                      f"pos={obs.position[i]:+.3f} rad temp={obs.temperature[i]:.1f} C")
                if obs.status[i] in (p.MOTOR_NO_REPLY, p.MOTOR_FAULT):
                    bad.append(i)
            if bad:
                print(f"slot(s) {bad} not answering or faulted: not moving anything. "
                      f"Check power, CAN wiring and that the motors are set to the MIT protocol; "
                      f"use --motors to test the others.")
                return 1

            phases = [(f"slot {i} alone", [i]) for i in slots]
            if len(slots) > 1:
                phases.append(("all together", slots))
            for name, group in phases:
                mc.off()
                time.sleep(0.3)
                centre = mc.observe().position
                print(f"phase '{name}' ...")
                stats = run_phase(mc, group, centre, a)
                for i in group:
                    moved = stats[i]["pmax"] - stats[i]["pmin"]
                    ok = moved >= 0.5 * 2 * abs(a.amp)
                    results[(name, i)] = (stats[i], ok, moved)
                    print(f"  slot {i}: moved {moved:.3f} rad (commanded {2 * abs(a.amp):.3f}), "
                          f"worst error {stats[i]['err']:.3f} rad, peak torque {stats[i]['tau']:.2f} N*m, "
                          f"{stats[i]['temp']:.0f} C   {'PASS' if ok else 'FAIL: did not move enough'}")
            mc.off()
            print("motors left OFF")
    except LinkLost as e:
        print(f"no answer from the board: {e}")
        return 2
    except Abort as e:
        print(f"STOP: {e}; all motors commanded OFF")
        return 1
    except MegaCanError as e:
        print(f"STOP: {type(e).__name__}: {e}; all motors commanded OFF")
        return 1
    except KeyboardInterrupt:
        print("STOP: Ctrl-C; all motors commanded OFF")
        return 1

    ok = all(r[1] for r in results.values())
    print("RESULT:", "ALL MOTORS MOVED" if ok else "SOME MOTORS DID NOT MOVE ENOUGH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
