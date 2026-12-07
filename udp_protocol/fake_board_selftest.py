#!/usr/bin/env python3
"""
Self-test against fake_board.py (no hardware). Starts the fake board in a thread
and checks:

  1. link + arming: state packets come back, motors OFF, last_cmd_seq follows seq
  2. helper == board: the bytes rs02_mit_helper makes for a command decode (via
     protocol.mit_unpack_command) to the values the simulated motor settles on
  3. fault flow: over-temp -> FAULT flag, fault word one tick later, RUN ignored,
     CLEAR_FAULT re-latches while hot, works once cool
  4. watchdog: 50 ms silence -> flag set, RUN ignored until an all-OFF packet

    python fake_board_selftest.py          # exit code 0 = all passed
"""

import socket
import sys
import threading
import time

import fake_board
import protocol as p
from rs02_mit_helper import Mit_Helper

PORT = 5055
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


class Client:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.05)
        self.seq = 0
        self.last = None

    def send(self, cmds):
        self.seq += 1
        self.sock.sendto(p.pack_command(self.seq, 0, cmds), ("127.0.0.1", PORT))
        try:
            self.last = p.unpack_state(self.sock.recvfrom(2048)[0])
        except (socket.timeout, ValueError):
            self.last = None
        return self.last

    def run_for(self, seconds, cmds, rate=200.0):
        end = time.monotonic() + seconds
        s = None
        while time.monotonic() < end:
            s = self.send(cmds) or s
            time.sleep(1.0 / rate)
        return s


def off():
    return [p.MotorCommand() for _ in range(p.NUM_MOTORS)]


def with_slot(i, cmd):
    c = off()
    c[i] = cmd
    return c


def main():
    board = fake_board.FakeBoard()
    threading.Thread(target=board.run, args=("127.0.0.1", PORT), daemon=True).start()
    time.sleep(0.3)
    c = Client()

    print("1. link and arming")
    s = c.run_for(0.4, off())
    check("state packets received", s is not None)
    check("all motors OFF", s is not None and all(m.status == p.MOTOR_OFF for m in s.motors))
    check("last_cmd_seq follows seq", s is not None and s.last_cmd_seq == c.seq, f"{s.last_cmd_seq} vs {c.seq}")

    print("2. helper bytes == what the board acts on")
    cmd = (0.4321, 0.0, 20.0, 1.0, 0.0)
    helper = bytes(Mit_Helper.gen_mit_data_packet(*cmd))
    check("helper bytes == protocol.mit_pack", helper == p.mit_pack(*cmd), helper.hex(" "))
    pq, vq, kpq, kdq, tq = p.mit_unpack_command(helper)
    s = c.run_for(2.0, with_slot(0, p.MotorCommand(p.MODE_RUN, cmd[0], cmd[1], cmd[2], cmd[3], cmd[4])))
    m = s.motors[0]
    check("motor 0 RUNNING", m.status == p.MOTOR_RUNNING)
    check("settles on the helper-quantized position", abs(m.position - pq) < 0.002,
          f"pos {m.position:+.5f}, quantized target {pq:+.5f}, asked {cmd[0]:+.5f}")
    c.run_for(0.2, off())

    print("3. fault flow (motor 1 over-temp)")
    run1 = with_slot(1, p.MotorCommand(p.MODE_RUN, 0.2, 0.0, 10.0, 1.0, 0.0))
    s = c.run_for(0.5, run1)
    check("motor 1 RUNNING before fault", s.motors[1].status == p.MOTOR_RUNNING)
    board.temp[1] = 140.0
    seen = []
    for _ in range(6):
        s = c.send(run1)
        seen.append((s.motors[1].status, s.motors[1].op_flags & p.OP_FAULT, s.motors[1].faults))
        time.sleep(0.005)
    check("FAULT flag raised", seen[-1][0] == p.MOTOR_FAULT and seen[-1][1] != 0)
    check("fault word arrives one tick after the flag",
          seen[0][2] == 0 and seen[-1][2] & p.FAULT_OVERTEMP != 0, f"first {seen[0][2]:#x}, later {seen[-1][2]:#x}")
    check("RUN ignored while faulted (zero torque)", abs(s.motors[1].torque) < 0.2, f"tau {s.motors[1].torque:+.3f}")
    clr = with_slot(1, p.MotorCommand(p.MODE_CLEAR_FAULT))
    c.send(clr)
    s = c.run_for(0.05, off())
    check("CLEAR_FAULT while still hot re-latches", s.motors[1].status == p.MOTOR_FAULT)
    board.temp[1] = 25.0
    c.run_for(0.05, off())
    c.send(clr)
    s = c.run_for(0.05, off())
    check("CLEAR_FAULT once cool clears it", s.motors[1].status == p.MOTOR_OFF and s.motors[1].faults == 0)
    s = c.run_for(0.4, run1)
    check("RUN works again after clearing", s.motors[1].status == p.MOTOR_RUNNING)
    c.run_for(0.1, off())

    print("4. watchdog")
    run0 = with_slot(0, p.MotorCommand(p.MODE_RUN, 0.3, 0.0, 10.0, 1.0, 0.0))
    c.run_for(0.3, run0)
    time.sleep(0.2)  # silence > 50 ms
    s = c.send(run0)
    check("watchdog flag set after silence", s is not None and s.flags & p.FLAG_WATCHDOG_TRIPPED != 0)
    check("RUN ignored until re-armed", s.motors[0].status != p.MOTOR_RUNNING)
    s = c.run_for(0.1, off())
    check("all-OFF packet clears the flag", s.flags & p.FLAG_WATCHDOG_TRIPPED == 0)
    s = c.run_for(0.4, run0)
    check("RUN works after re-arming", s.motors[0].status == p.MOTOR_RUNNING)
    c.send(off())

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
