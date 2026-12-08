#!/usr/bin/env python3
"""Tests mega_can_client.py against fake_board.py (in-process, no hardware).  exit 0 = pass"""
import sys
import threading
import time

import fake_board
import protocol as p
from mega_can_client_mit import BoardWatchdog, LinkLost, MegaCanClient, MotorFault

PORT = 5058
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def hold(mc, seconds, **kw):
    end, o = time.monotonic() + seconds, None
    while time.monotonic() < end:
        o = mc.step(**kw)
    return o


def main():
    board = fake_board.FakeBoard()
    threading.Thread(target=board.run, args=("127.0.0.1", PORT), daemon=True).start()
    time.sleep(0.3)

    print("1. connect")
    try:
        MegaCanClient("127.0.0.1", 5999).start(timeout_s=0.5)
        check("start() with no board raises LinkLost", False)
    except LinkLost:
        check("start() with no board raises LinkLost", True)
    mc = MegaCanClient("127.0.0.1", PORT).start()
    o = mc.observe()
    check("connected and armed", not o.flags & p.FLAG_WATCHDOG_TRIPPED and all(s == p.MOTOR_OFF for s in o.status))

    print("2. position targets")
    o = hold(mc, 1.5, p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])
    check("slot 0 tracks p_des", abs(o.position[0] - 0.3) < 0.01, f"pos {o.position[0]:+.4f}")
    check("slot 0 RUNNING, others OFF", o.status == [p.MOTOR_RUNNING, 0, 0, 0], str(o.status))

    print("3. torque-only")
    o = hold(mc, 0.6, tau_ff=[0, 0.1, 0, 0], active=[1])
    check("slot 1 moves under feed-forward torque", abs(o.velocity[1]) > 0.5 and abs(o.torque[1] - 0.1) < 0.05,
          f"vel {o.velocity[1]:+.2f} tau {o.torque[1]:+.3f}")

    print("4. slow policy does not trip the watchdog")
    o = mc.step(p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])
    time.sleep(0.4)
    o = mc.step(p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])
    check("still running after 400 ms between steps",
          not o.flags & p.FLAG_WATCHDOG_TRIPPED and o.status[0] == p.MOTOR_RUNNING)

    print("5. motor fault")
    board.temp[0] = 140.0
    try:
        for _ in range(100):
            mc.step(p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])
            time.sleep(0.005)
        check("step() raises MotorFault", False)
    except MotorFault as e:
        check("step() raises MotorFault for slot 0", e.slots == [0], str(e))
    time.sleep(0.1)
    check("all motors commanded OFF after the fault", all(c.mode == p.MODE_OFF for c in board.cmds))
    board.temp[0] = 25.0
    o = mc.recover()
    check("recover() clears the fault", o.status[0] == p.MOTOR_OFF and o.faults[0] == 0, str(o.status))
    o = hold(mc, 0.6, p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])
    check("motion works again", o.status[0] == p.MOTOR_RUNNING)

    print("6. board watchdog trip")
    board.trip_watchdog()
    try:
        for _ in range(100):
            mc.step(p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])
            time.sleep(0.005)
        check("step() raises BoardWatchdog", False)
    except BoardWatchdog:
        check("step() raises BoardWatchdog", True)
    o = mc.recover()
    check("recover() re-arms", not o.flags & p.FLAG_WATCHDOG_TRIPPED)
    o = hold(mc, 0.5, p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])
    check("motion works again", o.status[0] == p.MOTOR_RUNNING)

    print("7. shutdown")
    mc.close()
    time.sleep(0.1)
    check("close() leaves every motor OFF", all(c.mode == p.MODE_OFF for c in board.cmds))
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
