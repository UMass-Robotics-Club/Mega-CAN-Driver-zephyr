#!/usr/bin/env python3
"""
Large leg sweep in the MIT protocol: udp_protocol/leg_sweep.py (the 70-degree sweep filmed on
2026-12-02, private protocol) ported to mega_can_client_mit.py. Same profile, same limits, same
abort rules; the only difference is that the board speaks MIT to the motor.

Bench leg on motor slot 2 (can2), range recorded 2026-12-02: closed 2.457, open 4.309 rad. The
MIT position zero was checked on 2026-12-10 to be the same as the private one (3.163 rad both).

    python leg_sweep_mit.py                    # 3 cycles, 2.75 <-> 4.02 rad at 0.3 Hz, kp 15 kd 1.5
    python leg_sweep_mit.py --cycles 6
    python leg_sweep_mit.py --lo 2.9 --hi 3.9 --hz 0.25
    python leg_sweep_mit.py --board 127.0.0.1 --port 5058   # against fake_board.py --start-pos 3.2
    python leg_sweep_mit.py --policy-hz 50 --sync           # Jetson-policy style: plain step() at 50 Hz

Sequence: arm (all OFF, slot set to MIT) -> ramp from the current position to the centre (2 s)
-> sine between lo and hi with 1 s fade-in and a fade-out over the last cycle -> 1 s hold at
the centre -> OFF. Aborts (motors OFF) on: motor fault or no reply, board watchdog, lost link,
>25 % packet loss in the last second, a measured position outside [HARD_LO, HARD_HI], winding
above 70 C, or Ctrl-C.
Exit code 0 = swept at least 80 % of the commanded range, 1 = stopped or short, 2 = no board.
"""

import argparse
import math
import sys
import time

import protocol as p
from mega_can_client_mit import LinkLost, MegaCanClient, MegaCanError

SLOT = 2
LIM_LO, LIM_HI = 2.60, 4.15     # sweep targets must stay inside these (gateway clamps at 2.56/4.21)
HARD_LO, HARD_HI = 2.50, 4.27   # measured position outside these -> abort
START_MARGIN = 0.3              # refuse to start further than this outside the hard bounds
MAX_TEMP_C = 70.0
RATE = 200.0                    # default target updates per second (the client thread always sends at 200 Hz)


class Abort(Exception):
    pass


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--port", type=int, default=p.BOARD_PORT)
    ap.add_argument("--lo", type=float, default=2.75)
    ap.add_argument("--hi", type=float, default=4.02)
    ap.add_argument("--hz", type=float, default=0.3)
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--kp", type=float, default=15.0)
    ap.add_argument("--kd", type=float, default=1.5)
    ap.add_argument("--can-id", type=lambda x: int(x, 0), default=p.CAN_ID_DEFAULT)
    ap.add_argument("--policy-hz", type=float, default=RATE,
                    help="how often the script calls step(), like a policy loop (default 200)")
    ap.add_argument("--sync", action="store_true",
                    help="call step() with sync=True (waits ~2 board ticks for fresh feedback), "
                         "the client default a Jetson policy would use")
    a = ap.parse_args()

    if not (LIM_LO <= a.lo < a.hi <= LIM_HI):
        sys.exit(f"lo/hi must satisfy {LIM_LO} <= lo < hi <= {LIM_HI}")
    if a.kp > 25 or a.hz > 0.5:
        sys.exit("refusing kp > 25 or hz > 0.5 in this bench script")

    centre = (a.lo + a.hi) / 2
    amp = (a.hi - a.lo) / 2
    t_sine = a.cycles / a.hz
    fade = 1.0 / a.hz
    if not 1.0 <= a.policy_hz <= RATE:
        sys.exit(f"--policy-hz must be 1..{RATE:.0f}")
    print(f"MIT sweep {a.lo:.2f} <-> {a.hi:.2f} rad ({math.degrees(amp):.0f} deg each side of "
          f"{centre:.3f}), {a.hz} Hz x {a.cycles}, kp {a.kp} kd {a.kd}, slot {SLOT}, "
          f"step() at {a.policy_hz:.0f} Hz sync={a.sync}")

    lo_seen = hi_seen = None
    steps = 0
    peak_tau = 0.0
    try:
        with MegaCanClient(a.board, a.port, proto=p.PROTO_MIT, can_id=a.can_id,
                           check_slots=[SLOT]) as mc:
            o = mc.observe()
            start = o.position[SLOT]
            print(f"start position {start:+.3f} rad, temp {o.temperature[SLOT]:.0f} C, "
                  f"protocol {['private', 'MIT'][o.proto[SLOT]]}")
            if not HARD_LO - START_MARGIN <= start <= HARD_HI + START_MARGIN:
                raise Abort(f"start {start:+.3f} rad is far outside {HARD_LO}..{HARD_HI}: "
                            "wrong motor or zero? not moving")

            window = []                      # (sent, lost) per step, last second
            steps = 0
            last_print = -1.0
            period = 1.0 / a.policy_hz
            nxt = time.monotonic()
            for name, dur in (("ramp", 2.0), ("sweep", t_sine), ("hold", 1.0)):
                ts = time.monotonic()
                while (t := time.monotonic() - ts) < dur:
                    if name == "ramp":
                        target = start + (centre - start) * (t / dur)
                    elif name == "sweep":
                        env = min(1.0, t / 1.0, max(0.0, (dur - t) / fade))
                        target = centre + env * amp * math.sin(2 * math.pi * a.hz * t)
                    else:
                        target = centre
                    target = min(max(target, LIM_LO), LIM_HI)
                    want = [0.0] * p.NUM_MOTORS
                    want[SLOT] = target
                    # raises (and turns everything OFF) on fault / no reply / watchdog / link
                    o = mc.step(p_des=want, kp=a.kp, kd=a.kd, active=[SLOT], sync=a.sync)
                    steps += 1
                    pos, tau, temp = o.position[SLOT], o.torque[SLOT], o.temperature[SLOT]

                    if name != "ramp" and not HARD_LO <= pos <= HARD_HI:
                        raise Abort(f"position {pos:+.3f} outside {HARD_LO}..{HARD_HI}")
                    if temp > MAX_TEMP_C:
                        raise Abort(f"temperature {temp:.0f} C")
                    window = (window + [(mc.sent, mc.lost)])[-max(2, int(a.policy_hz)):]
                    if len(window) >= max(2, int(a.policy_hz / 4)):
                        ds = window[-1][0] - window[0][0]
                        dl = window[-1][1] - window[0][1]
                        if ds and dl / ds > 0.25:
                            raise Abort("packet loss over 25 %")

                    lo_seen = pos if lo_seen is None else min(lo_seen, pos)
                    hi_seen = pos if hi_seen is None else max(hi_seen, pos)
                    peak_tau = max(peak_tau, abs(tau))
                    if time.monotonic() - last_print >= 0.5:
                        last_print = time.monotonic()
                        print(f"  {name:5s} want {target:+.3f}  pos {pos:+.3f}  "
                              f"tau {tau:+.2f} Nm  {temp:.0f} C")
                    nxt += period
                    time.sleep(max(0.0, nxt - time.monotonic()))
            mc.off()
            sent, lost = mc.sent, mc.lost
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

    swept = hi_seen - lo_seen
    ok = swept >= 0.8 * (a.hi - a.lo)
    print(f"done: swept {lo_seen:+.3f} .. {hi_seen:+.3f} rad ({math.degrees(swept):.0f} deg of "
          f"{math.degrees(a.hi - a.lo):.0f} commanded), peak |torque| {peak_tau:.2f} Nm, "
          f"{sent} packets, {lost} lost, {steps} step() calls; motors OFF")
    print("RESULT:", "PASS" if ok else "FAIL: swept less than 80 % of the commanded range")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
