#!/usr/bin/env python3
"""
Tests mega_can_client_mit.py against fake_board.py (the project's fake board, unmodified), in-process,
no hardware.  exit 0 = pass

fake_board.py does not model what the MOTORS speak: its motors always answer. For the mismatch and
detection checks this file subclasses FakeBoard (MotorProtoBoard below) so that a motor only answers
when the board's slot protocol equals the protocol the motor itself is set to.
"""
import sys
import threading
import time

import fake_board
import protocol as p
from mega_can_client_mit import (BoardWatchdog, MegaCanClient, MotorFault, ProtocolMismatch,
                                 ProtocolRejected)

STALE_S = 0.050
MOTOR_PROTO = {"mit": p.PROTO_MIT, "private": p.PROTO_RS_PRIVATE, "none": None}
results = []
_port = [5400]


class MotorProtoBoard(fake_board.FakeBoard):
    """FakeBoard whose motors only answer in the protocol they are set to (test-only)."""

    def __init__(self, motors):
        super().__init__()
        self.motor_proto = [MOTOR_PROTO[m] for m in motors]
        self.reply_time = [None] * p.NUM_MOTORS

    def _matches(self, i):
        return self.motor_proto[i] is not None and self.motor_proto[i] == self.proto[i]

    def apply_command(self, seq, cmds):
        ok = super().apply_command(seq, cmds)
        for i in range(p.NUM_MOTORS):
            if not self._matches(i):
                self.cmds[i] = p.MotorCommand()      # a motor that does not understand does not move
        return ok

    def fill_sensors(self):
        super().fill_sensors()
        now = time.monotonic()
        for i, m in enumerate(self.state.motors):
            if self._matches(i):
                self.reply_time[i] = now
            if self.reply_time[i] is None or now - self.reply_time[i] > STALE_S:
                m.status, m.faults = p.MOTOR_NO_REPLY, 0
                m.position = m.velocity = m.torque = m.temperature_c = 0.0


def check(name, ok, detail=""):
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def board(motors):
    _port[0] += 1
    b = MotorProtoBoard(motors)
    threading.Thread(target=b.run, args=("127.0.0.1", _port[0]), daemon=True).start()
    time.sleep(0.25)
    return b, _port[0]


def hold(mc, seconds, **kw):
    end, o = time.monotonic() + seconds, None
    while time.monotonic() < end:
        o = mc.step(**kw)
    return o


RUN0 = dict(p_des=[0.3, 0, 0, 0], kp=20, kd=1, active=[0])


def main():
    print("1. switches to MIT by default")
    b, port = board(("mit",) * 4)
    check("board starts in the private protocol", b.proto == [p.PROTO_RS_PRIVATE] * 4)
    with MegaCanClient("127.0.0.1", port) as mc:
        check("board slots are now MIT", b.proto == [p.PROTO_MIT] * 4, str(b.proto))
        o = mc.observe()
        check("obs.proto reports MIT and all motors answer",
              o.proto == [p.PROTO_MIT] * 4 and all(s == p.MOTOR_OFF for s in o.status))
        o = hold(mc, 1.5, **RUN0)
        check("slot 0 tracks p_des in MIT", abs(o.position[0] - 0.3) < 0.01 and o.status[0] == p.MOTOR_RUNNING,
              f"pos {o.position[0]:+.4f}")
        time.sleep(0.4)
        o = mc.step(**RUN0)
        check("slow policy does not trip the watchdog", not o.flags & p.FLAG_WATCHDOG_TRIPPED)
    time.sleep(0.1)
    check("close() leaves every motor OFF", all(c.mode == p.MODE_OFF for c in b.cmds))

    print("2. motors still set to the private protocol")
    b, port = board(("private",) * 4)
    try:
        MegaCanClient("127.0.0.1", port).start()
        check("start() raises ProtocolMismatch", False)
    except ProtocolMismatch as e:
        check("start() raises ProtocolMismatch, motors answer private",
              e.slots == [0, 1, 2, 3] and all(v == p.PROTO_RS_PRIVATE for v in e.found.values()))
    with MegaCanClient("127.0.0.1", port, proto=p.PROTO_RS_PRIVATE) as mc:
        o = hold(mc, 1.0, **RUN0)
        check("proto=PRIVATE works for those motors", o.status[0] == p.MOTOR_RUNNING and abs(o.position[0] - 0.3) < 0.02)

    print("3. mixed and missing motors")
    b, port = board(("mit", "private", "mit", "none"))
    try:
        MegaCanClient("127.0.0.1", port).start()
        check("mixed set raises ProtocolMismatch", False)
    except ProtocolMismatch as e:
        check("slot 1 answers private, slot 3 answers nothing",
              e.slots == [1, 3] and e.found == {1: p.PROTO_RS_PRIVATE, 3: None}, f"slots {e.slots} found {e.found}")
    with MegaCanClient("127.0.0.1", port, check_slots=[0, 2]) as mc:
        check("check_slots=[0, 2] skips the others", mc.observe().status[0] == p.MOTOR_OFF)

    print("4. detect_protocol / set_protocol while running")
    b, port = board(("mit", "private", "mit", "mit"))
    with MegaCanClient("127.0.0.1", port, check_protocol=False) as mc:
        found = mc.detect_protocol([0, 1])
        check("detect_protocol finds MIT and private", found == {0: p.PROTO_MIT, 1: p.PROTO_RS_PRIVATE}, str(found))
        check("client's configured protocol is restored", mc.observe().proto == [p.PROTO_MIT] * 4)
        hold(mc, 0.5, **RUN0)
        mc.set_protocol([0], p.PROTO_RS_PRIVATE)
        time.sleep(0.2)
        check("set_protocol turned the running slot OFF first and the board accepted",
              b.proto[0] == p.PROTO_RS_PRIVATE and b.cmds[0].mode == p.MODE_OFF)
        mc.set_protocol([0], p.PROTO_MIT)
        o = hold(mc, 0.6, **RUN0)
        check("back in MIT the motor runs again", o.status[0] == p.MOTOR_RUNNING)
        mc.set_protocol([2], p.PROTO_MIT, can_id=0x21)
        time.sleep(0.1)
        check("can_id change reaches the state", mc.observe().state.motors[2].can_id == 0x21)

    print("5. board rejects a protocol change on a running slot")
    b, port = board(("mit",) * 4)
    with MegaCanClient("127.0.0.1", port) as mc:
        hold(mc, 0.4, **RUN0)
        mc._proto[0] = p.PROTO_RS_PRIVATE        # bypass set_protocol(): change while RUN
        try:
            for _ in range(50):
                mc.step(**RUN0)
                time.sleep(0.005)
            check("step() raises ProtocolRejected", False)
        except ProtocolRejected:
            check("step() raises ProtocolRejected", True)
        check("board kept MIT on that slot", b.proto[0] == p.PROTO_MIT)
        mc._proto[0] = p.PROTO_MIT
        mc.recover()
        o = hold(mc, 0.5, **RUN0)
        check("recover() then motion works", o.status[0] == p.MOTOR_RUNNING)

    print("6. fault and watchdog")
    b, port = board(("mit",) * 4)
    with MegaCanClient("127.0.0.1", port) as mc:
        hold(mc, 0.4, **RUN0)
        b.temp[0] = 140.0
        try:
            for _ in range(100):
                mc.step(**RUN0)
                time.sleep(0.005)
            check("step() raises MotorFault", False)
        except MotorFault as e:
            check("step() raises MotorFault for slot 0", e.slots == [0], str(e))
        b.temp[0] = 25.0
        mc.recover()
        o = hold(mc, 0.5, **RUN0)
        check("motion works after the fault clears", o.status[0] == p.MOTOR_RUNNING)
        b.trip_watchdog()
        try:
            for _ in range(100):
                mc.step(**RUN0)
                time.sleep(0.005)
            check("step() raises BoardWatchdog", False)
        except BoardWatchdog:
            check("step() raises BoardWatchdog", True)
        mc.recover()
        o = hold(mc, 0.5, **RUN0)
        check("motion works after re-arming", o.status[0] == p.MOTOR_RUNNING)

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
