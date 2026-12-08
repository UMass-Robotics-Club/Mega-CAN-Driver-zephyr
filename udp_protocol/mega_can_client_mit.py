#!/usr/bin/env python3
"""
Jetson-side interface to the Mega-CAN board (protocol v4, see protocol.py).

Give the policy one call: send motor targets, get the latest readings back.

    from mega_can_client import MegaCanClient

    with MegaCanClient("192.168.10.2") as mc:         # arms the board
        obs = mc.step(p_des=[0, 0, 3.3, 0], kp=15, kd=1.5, active=[2])
        print(obs.position, obs.torque, obs.status)
        obs = mc.step(tau_ff=[0, 0, 0.5, 0], active=[2])   # torque-only also works

What it does for you
  - owns the UDP socket and the packet sequence numbers
  - arms the board (all-OFF packet) before any motion
  - a background thread re-sends the latest targets at `rate_hz` (default 200 Hz), so a slow
    policy step can never trip the board's 50 ms watchdog
  - step() raises instead of continuing when something is wrong (link lost, board watchdog
    tripped, an active motor faulted or silent) and first commands every motor OFF
  - close() / leaving the `with` block leaves every motor OFF

Values are SI: rad, rad/s, N*m. The board clamps to the motor limits and the per-joint soft
limits, so this module does not repeat them. Targets are floats, never raw CAN bytes.
"""

import atexit
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import List, Optional

import protocol as p


class MegaCanError(Exception):
    pass


class LinkLost(MegaCanError):
    """No state packet from the board recently."""


class BoardWatchdog(MegaCanError):
    """The board's 50 ms watchdog tripped (motors were turned off)."""


class MotorFault(MegaCanError):
    def __init__(self, slots, state):
        self.slots, self.state = slots, state
        super().__init__("motor(s) " + ", ".join(
            f"{i} status={state.motors[i].status} faults={p.fault_text(state.motors[i].faults)}"
            for i in slots))


@dataclass
class Obs:
    position: List[float]       # rad
    velocity: List[float]       # rad/s
    torque: List[float]         # N*m
    temperature: List[float]    # deg C
    status: List[int]           # p.MOTOR_OFF / RUNNING / FAULT / NO_REPLY
    faults: List[int]           # fault words
    flags: int                  # board flags (p.FLAG_*)
    age_s: float                # how old this state is
    state: p.State = field(repr=False, default=None)   # the full state packet


def _vec(x, default=0.0):
    if x is None:
        return [default] * p.NUM_MOTORS
    try:
        v = [float(a) for a in x]
    except TypeError:
        return [float(x)] * p.NUM_MOTORS
    if len(v) != p.NUM_MOTORS:
        raise ValueError(f"expected {p.NUM_MOTORS} values, got {len(v)}")
    return v


class MegaCanClient:
    def __init__(self, board=p.BOARD_IP, port=p.BOARD_PORT, rate_hz=200.0,
                 max_age_s=0.1, recv_timeout_s=0.01):
        self.addr = (board, port)
        self.period = 1.0 / rate_hz
        self.max_age_s = max_age_s
        self.recv_timeout_s = recv_timeout_s
        self.sent = 0
        self.lost = 0
        self._lock = threading.Lock()
        self._cond = threading.Condition()
        self._cmds = [p.MotorCommand() for _ in range(p.NUM_MOTORS)]
        self._active = []
        self._hold = {}                 # slot -> [mode, ticks left] one-shot modes
        self._state = None
        self._state_t = 0.0
        self._ticks = 0
        self._seq = 0
        self._stop = threading.Event()
        self._thread = None
        self._sock = None
        self._t0 = time.monotonic()

    # ---- lifecycle -------------------------------------------------------
    def start(self, timeout_s=2.0):
        if self._thread is not None:
            return self
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.settimeout(self.recv_timeout_s)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        atexit.register(self.close)
        self._wait_clear(timeout_s)
        return self

    def _wait_clear(self, timeout_s):
        """Wait until the board answers and its watchdog flag is clear (armed)."""
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            time.sleep(self.period)
            s, age = self._latest()
            if s is not None and age < self.max_age_s and not s.flags & p.FLAG_WATCHDOG_TRIPPED:
                return
        raise LinkLost(f"no usable state packet from {self.addr[0]}:{self.addr[1]} "
                       "(cable, host IP 192.168.10.1/24, board app running?)")

    def close(self):
        if self._thread is None:
            return
        self._force_off()
        time.sleep(3 * self.period)          # let a few OFF packets go out
        self._stop.set()
        self._thread.join(timeout=1.0)
        self._thread = None
        for _ in range(5):                   # belt and braces: OFF with the socket directly
            self._seq += 1
            try:
                self._sock.sendto(p.pack_command(self._seq, 0, [p.MotorCommand()
                                                  for _ in range(p.NUM_MOTORS)]), self.addr)
            except OSError:
                break
            time.sleep(0.005)
        self._sock.close()
        atexit.unregister(self.close)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()

    # ---- the interface the policy uses --------------------------------------
    def step(self, p_des=None, v_des=None, kp=None, kd=None, tau_ff=None, active=None,
             sync=True, check=True):
        """Set targets for the `active` motor slots (default all; the rest are commanded OFF)
        and return the newest readings as an Obs. Each argument is a scalar or 4 values.
        Torque-only: leave kp=kd=None (0) and pass tau_ff. sync=True waits (a few ms) until
        the board has answered with the new targets applied."""
        slots = list(range(p.NUM_MOTORS)) if active is None else sorted(set(int(a) for a in active))
        if any(not 0 <= i < p.NUM_MOTORS for i in slots):
            raise ValueError(f"active slots must be 0..{p.NUM_MOTORS - 1}")
        P, V, KP, KD, T = _vec(p_des), _vec(v_des), _vec(kp), _vec(kd), _vec(tau_ff)
        cmds = [p.MotorCommand(p.MODE_RUN, P[i], V[i], KP[i], KD[i], T[i]) if i in slots
                else p.MotorCommand() for i in range(p.NUM_MOTORS)]
        return self._apply(cmds, slots, sync, check)

    def step_commands(self, cmds, sync=True, check=True):
        """Same as step() with explicit MotorCommand objects (one per slot)."""
        if len(cmds) != p.NUM_MOTORS:
            raise ValueError(f"need {p.NUM_MOTORS} MotorCommand objects")
        return self._apply(list(cmds), [i for i, c in enumerate(cmds) if c.mode == p.MODE_RUN],
                           sync, check)

    def observe(self):
        """Latest readings without changing the targets."""
        s, age = self._latest()
        if s is None:
            raise LinkLost("no state received yet")
        return self._obs(s, age)

    def off(self, sync=True):
        """Command every motor OFF."""
        self._force_off()
        if sync:
            self._wait_ticks(2)
        return self.observe()

    def clear_fault(self, slots=None):
        """One-shot CLEAR_FAULT for the given slots (default all), then back to OFF."""
        self._oneshot(p.MODE_CLEAR_FAULT, slots, ticks=5)

    def set_zero(self, slots=None):
        """One-shot SET_ZERO (the board only zeroes a stopped motor), then back to OFF."""
        self._oneshot(p.MODE_SET_ZERO, slots, ticks=20)

    def recover(self, timeout_s=3.0):
        """After an exception: motors OFF, re-arm the board, clear latched faults.
        Returns an Obs. Motion only resumes with the next step()."""
        self._force_off()
        s, _ = self._latest()
        slots = [i for i, m in enumerate(s.motors) if m.status == p.MOTOR_FAULT] if s else []
        self._wait_clear(timeout_s)
        if slots:
            self.clear_fault(slots)
            self._wait_ticks(8)
        return self.observe()

    # ---- internals --------------------------------------------------------
    def _oneshot(self, mode, slots, ticks):
        slots = range(p.NUM_MOTORS) if slots is None else slots
        with self._lock:
            for i in slots:
                self._hold[int(i)] = [mode, ticks]
        self._wait_ticks(ticks + 2)

    def _force_off(self):
        with self._lock:
            self._cmds = [p.MotorCommand() for _ in range(p.NUM_MOTORS)]
            self._active = []

    def _apply(self, cmds, slots, sync, check):
        with self._lock:
            self._cmds, self._active = cmds, slots
        if sync:
            self._wait_ticks(2)
        s, age = self._latest()
        if check:
            self._check(s, age, slots)
        if s is None:
            raise LinkLost("no state received yet")
        return self._obs(s, age)

    def _check(self, s, age, slots):
        if s is None or age > self.max_age_s:
            self._force_off()
            raise LinkLost(f"no state packet for {age * 1e3:.0f} ms" if s else "no state received yet")
        if s.flags & p.FLAG_WATCHDOG_TRIPPED:
            self._force_off()
            raise BoardWatchdog("board watchdog tripped; motors were turned off (call recover())")
        bad = [i for i in slots if s.motors[i].status in (p.MOTOR_FAULT, p.MOTOR_NO_REPLY)]
        if bad:
            self._force_off()
            raise MotorFault(bad, s)

    def _wait_ticks(self, n, timeout_s=0.5):
        with self._cond:
            target = self._ticks + n
            self._cond.wait_for(lambda: self._ticks >= target, timeout=timeout_s)

    def _latest(self):
        with self._cond:
            s, t = self._state, self._state_t
        return s, (time.monotonic() - t) if s is not None else float("inf")

    @staticmethod
    def _obs(s, age):
        m = s.motors
        return Obs([x.position for x in m], [x.velocity for x in m], [x.torque for x in m],
                   [x.temperature_c for x in m], [x.status for x in m], [x.faults for x in m],
                   s.flags, age, s)

    def _run(self):
        nxt = time.monotonic()
        while not self._stop.is_set():
            with self._lock:
                cmds = list(self._cmds)
                for slot in list(self._hold):
                    mode, left = self._hold[slot]
                    cmds[slot] = p.MotorCommand(mode)
                    if left <= 1:
                        del self._hold[slot]
                    else:
                        self._hold[slot][1] = left - 1
            self._seq += 1
            s = None
            try:
                self._sock.sendto(p.pack_command(self._seq, int((time.monotonic() - self._t0) * 1e6),
                                                 cmds), self.addr)
                self.sent += 1
                s = p.unpack_state(self._sock.recvfrom(2048)[0])
            except (socket.timeout, ValueError, OSError):
                self.lost += 1
            with self._cond:
                if s is not None:
                    self._state, self._state_t = s, time.monotonic()
                self._ticks += 1
                self._cond.notify_all()
            nxt += self.period
            delay = nxt - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                nxt = time.monotonic()


if __name__ == "__main__":
    import argparse
    import math
    ap = argparse.ArgumentParser(description="small demo: sine on one slot")
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--port", type=int, default=p.BOARD_PORT)
    ap.add_argument("--slot", type=int, default=0)
    ap.add_argument("--amp", type=float, default=0.1)
    ap.add_argument("--seconds", type=float, default=5.0)
    a = ap.parse_args()
    with MegaCanClient(a.board, a.port) as mc:
        t0 = time.monotonic()
        centre = mc.observe().position[a.slot]
        last_print = -1.0
        while (t := time.monotonic() - t0) < a.seconds:
            ramp = min(1.0, t / 2.0)
            o = mc.step(p_des=centre + ramp * a.amp * math.sin(2 * math.pi * 0.25 * t),
                        kp=5.0, kd=1.0, active=[a.slot])
            time.sleep(0.02)                 # a slow policy step: the thread keeps the board alive
            if t - last_print >= 1.0:
                last_print = t
                print(f"t={t:4.1f} pos={o.position[a.slot]:+.3f} tau={o.torque[a.slot]:+.2f} "
                      f"T={o.temperature[a.slot]:.0f}C lost={mc.lost}")
        print("done; motors left OFF")