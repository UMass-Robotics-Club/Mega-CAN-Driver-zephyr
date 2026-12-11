#!/usr/bin/env python3
"""
Jetson-side interface to the Mega-CAN board for the protocol.py with per-slot `proto` / `can_id`
(v4). The policy sends motor targets and gets the latest readings back. By default every slot
is switched to the MIT protocol.

    from mega_can_client_mit import MegaCanClient

    with MegaCanClient("192.168.10.2") as mc:          # arms the board, selects MIT, checks the motors
        obs = mc.step(p_des=[0, 0, 3.3, 0], kp=15, kd=1.5, active=[2])
        print(obs.position, obs.torque, obs.status, obs.proto)

What "protocol" means here
  `proto` in a command slot tells the BOARD which CAN protocol to speak on that slot (MIT or the
  Robstride private protocol). The board only accepts a change while the slot is OFF. This client
  sends proto=PROTO_MIT in every packet from the very first all-OFF packet, which is the switch.
  It does NOT reprogram the motor itself: a motor that is still set to the private protocol will
  not answer MIT frames. start() detects that (the slot reads NO_REPLY), probes which protocol the
  motor does answer, and raises ProtocolMismatch. Switching the motor's own protocol is a one-time
  step done with the Robstride tools and a motor power cycle (manual 4.1.12 / 6.11), not here.

What the client does for you (same as before)
  - owns the UDP socket and the sequence numbers; arms the board with all-OFF packets
  - a background thread re-sends the latest targets at `rate_hz` (200 Hz), so a slow policy can
    never trip the board's 50 ms watchdog
  - step() raises instead of continuing when something is wrong and first commands every motor OFF
  - close() / leaving the `with` block leaves every motor OFF
"""

import atexit
import dataclasses
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import List

import protocol as p

PROTO_NAMES = {p.PROTO_MIT: "MIT", p.PROTO_RS_PRIVATE: "private"}
_FAULT_BITS = {p.FAULT_UNDERVOLTAGE: "undervoltage", p.FAULT_OVERCURRENT: "overcurrent",
               p.FAULT_OVERTEMP: "overtemp", p.FAULT_ENCODER: "encoder",
               p.FAULT_OVERLOAD: "overload", p.FAULT_UNCALIBRATED: "uncalibrated"}


def _fault_text(word):
    names = [n for b, n in _FAULT_BITS.items() if word & b]
    return f"0x{word:02x}" + (f" ({', '.join(names)})" if names else "")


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
            f"{i} status={state.motors[i].status} faults={_fault_text(state.motors[i].faults)}"
            for i in slots))


class ProtocolRejected(MegaCanError):
    """The board refused a proto/can_id change (slot was not OFF, or unknown proto)."""


class ProtocolMismatch(MegaCanError):
    """Slots that do not answer in the requested protocol. `found` maps slot -> the protocol the
    motor does answer (PROTO_MIT / PROTO_RS_PRIVATE) or None if it answers neither."""

    def __init__(self, slots, wanted, found):
        self.slots, self.wanted, self.found = slots, wanted, found
        lines = []
        for i in slots:
            f = found.get(i)
            if f is None:
                lines.append(f"slot {i}: no answer in {PROTO_NAMES[wanted[i]]} or in the other "
                             "protocol (motor unpowered, wrong CAN ID or bus?)")
            else:
                lines.append(f"slot {i}: no answer in {PROTO_NAMES[wanted[i]]}, but it answers in "
                             f"{PROTO_NAMES[f]}: the motor itself is set to {PROTO_NAMES[f]}. The proto "
                             "field only selects what the board speaks. Switch the motor to MIT "
                             "(Robstride type 25 / Command 8 frame, then power-cycle the motor), or "
                             f"pass proto=p.{'PROTO_MIT' if f == p.PROTO_MIT else 'PROTO_RS_PRIVATE'}")
        super().__init__("; ".join(lines))


@dataclass
class Obs:
    position: List[float]       # rad
    velocity: List[float]       # rad/s
    torque: List[float]         # N*m
    temperature: List[float]    # deg C
    status: List[int]           # p.MOTOR_OFF / RUNNING / FAULT / NO_REPLY
    faults: List[int]           # fault bits (p.FAULT_*)
    proto: List[int]            # protocol the client is commanding per slot
    flags: int                  # board flags (p.FLAG_*)
    age_s: float                # how old this state is
    state: p.State = field(repr=False, default=None)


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


def _ivec(x):
    try:
        v = [int(a) for a in x]
    except TypeError:
        return [int(x)] * p.NUM_MOTORS
    if len(v) != p.NUM_MOTORS:
        raise ValueError(f"expected {p.NUM_MOTORS} values, got {len(v)}")
    return v


class MegaCanClient:
    def __init__(self, board=p.BOARD_IP, port=p.BOARD_PORT, rate_hz=200.0, max_age_s=0.1,
                 recv_timeout_s=0.01, proto=p.PROTO_MIT, can_id=p.CAN_ID_DEFAULT,
                 check_protocol=True, check_slots=None):
        """proto / can_id: one value for all slots or four. check_protocol: in start(), verify
        that every slot in check_slots (default all) answers in `proto`."""
        self.addr = (board, port)
        self.period = 1.0 / rate_hz
        self.max_age_s = max_age_s
        self.recv_timeout_s = recv_timeout_s
        self.check_protocol = check_protocol
        self.check_slots = list(range(p.NUM_MOTORS)) if check_slots is None else sorted(set(check_slots))
        self.sent = self.lost = self.proto_rejections = 0
        self._proto = _ivec(proto)
        self._can_id = _ivec(can_id)
        for v in self._proto:
            if v not in PROTO_NAMES:
                raise ValueError(f"unknown proto {v}")
        self._io = threading.Lock()          # held while the thread (or a probe) uses the socket
        self._lock = threading.Lock()
        self._cond = threading.Condition()
        self._cmds = [p.MotorCommand() for _ in range(p.NUM_MOTORS)]
        self._active = []
        self._hold = {}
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
        self._thread.start()                 # first packets are all-OFF with proto = self._proto
        atexit.register(self.close)
        try:
            self._wait_clear(timeout_s)
            if self.check_protocol:
                self._verify_protocols()
        except MegaCanError:
            self.close()
            raise
        return self

    def _wait_clear(self, timeout_s):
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
        time.sleep(3 * self.period)
        self._stop.set()
        self._thread.join(timeout=1.0)
        self._thread = None
        for _ in range(5):
            self._seq += 1
            try:
                self._sock.sendto(p.pack_command(self._seq, 0, self._effective(
                    [p.MotorCommand() for _ in range(p.NUM_MOTORS)])), self.addr)
            except OSError:
                break
            time.sleep(0.005)
        self._sock.close()
        atexit.unregister(self.close)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()

    # ---- protocol selection and detection ------------------------------------
    def set_protocol(self, slots, proto, can_id=None):
        """Select the CAN protocol (and optionally the motor CAN ID) the board uses on `slots`.
        The slots are commanded OFF first, because the board only accepts a change while OFF.
        Raises ProtocolRejected if the board refuses it."""
        slots = sorted({int(i) for i in slots})
        if any(not 0 <= i < p.NUM_MOTORS for i in slots):
            raise ValueError(f"slots must be 0..{p.NUM_MOTORS - 1}")
        if proto not in PROTO_NAMES:
            raise ValueError(f"unknown proto {proto}")
        with self._lock:
            for i in slots:
                self._cmds[i] = p.MotorCommand()
            self._active = [i for i in self._active if i not in slots]
        self._wait_ticks(3)                  # the board now has these slots OFF
        before = self.proto_rejections
        with self._lock:
            for i in slots:
                self._proto[i] = proto
                if can_id is not None:
                    self._can_id[i] = int(can_id)
        self._wait_ticks(4)
        if self.proto_rejections != before:
            raise ProtocolRejected(f"board rejected proto={PROTO_NAMES[proto]} for slots {slots}")

    def detect_protocol(self, slots=None, settle_s=0.12, timeout_s=0.4):
        """Which protocol does each motor answer? Returns {slot: PROTO_MIT | PROTO_RS_PRIVATE | None}.
        Tries MIT first, then private, with the slot OFF (the board just sends Stop frames), and
        puts the client's configured protocol back afterwards."""
        slots = list(range(p.NUM_MOTORS)) if slots is None else sorted(set(slots))
        found = {}
        for i in slots:
            keep = self._proto[i]
            found[i] = None
            try:
                for cand in (p.PROTO_MIT, p.PROTO_RS_PRIVATE):
                    self.set_protocol([i], cand)
                    time.sleep(settle_s)     # old feedback (< 50 ms) must have expired
                    end = time.monotonic() + timeout_s
                    while time.monotonic() < end:
                        s, age = self._latest()
                        if s is not None and age < self.max_age_s and \
                                s.motors[i].status != p.MOTOR_NO_REPLY:
                            found[i] = cand
                            break
                        time.sleep(self.period)
                    if found[i] is not None:
                        break
            finally:
                self.set_protocol([i], keep)
        return found

    def _verify_protocols(self):
        """After start(): every checked slot must answer in the requested protocol."""
        slots = self.check_slots
        before = 0                           # any rejection since start() is a failure
        end = time.monotonic() + 1.0
        missing = list(slots)
        while time.monotonic() < end:
            s, age = self._latest()
            missing = [i for i in slots if s is None or s.motors[i].status == p.MOTOR_NO_REPLY]
            if not missing:
                break
            time.sleep(self.period)
        if self.proto_rejections != before:
            raise ProtocolRejected("the board rejected the protocol selection at start-up")
        if missing:
            found = self.detect_protocol(missing)
            raise ProtocolMismatch(missing, list(self._proto), found)

    # ---- the interface the policy uses --------------------------------------
    def step(self, p_des=None, v_des=None, kp=None, kd=None, tau_ff=None, active=None,
             sync=True, check=True):
        """Set targets for the `active` slots (default all; the rest are commanded OFF) and return
        the newest readings. Arguments are scalars or 4 values. Torque-only: leave kp=kd=None and
        pass tau_ff. sync=True waits about two ticks so the readings reflect the new targets."""
        slots = list(range(p.NUM_MOTORS)) if active is None else sorted(set(int(a) for a in active))
        if any(not 0 <= i < p.NUM_MOTORS for i in slots):
            raise ValueError(f"active slots must be 0..{p.NUM_MOTORS - 1}")
        P, V, KP, KD, T = _vec(p_des), _vec(v_des), _vec(kp), _vec(kd), _vec(tau_ff)
        cmds = [p.MotorCommand(p.MODE_RUN, P[i], V[i], KP[i], KD[i], T[i]) if i in slots
                else p.MotorCommand() for i in range(p.NUM_MOTORS)]
        return self._apply(cmds, slots, sync, check)

    def step_commands(self, cmds, sync=True, check=True):
        """Same as step() with explicit MotorCommand objects (proto / can_id in them are replaced
        by the client's own selection, so they cannot disagree with it)."""
        if len(cmds) != p.NUM_MOTORS:
            raise ValueError(f"need {p.NUM_MOTORS} MotorCommand objects")
        return self._apply(list(cmds), [i for i, c in enumerate(cmds) if c.mode == p.MODE_RUN],
                           sync, check)

    def observe(self):
        s, age = self._latest()
        if s is None:
            raise LinkLost("no state received yet")
        return self._obs(s, age)

    def off(self, sync=True):
        self._force_off()
        if sync:
            self._wait_ticks(2)
        return self.observe()

    def set_zero(self, slots=None):
        """One-shot SET_ZERO for the slots (default all). Call off() first: each slot returns to
        its last commanded state afterwards."""
        slots = range(p.NUM_MOTORS) if slots is None else slots
        with self._lock:
            for i in slots:
                self._hold[int(i)] = [p.MODE_SET_ZERO, 20]
        self._wait_ticks(22)

    def recover(self, timeout_s=3.0):
        """After an exception: motors OFF, board re-armed. Motion resumes with the next step()."""
        self._force_off()
        self._wait_clear(timeout_s)
        self._wait_ticks(4)
        return self.observe()

    # ---- internals --------------------------------------------------------
    def _force_off(self):
        with self._lock:
            self._cmds = [p.MotorCommand() for _ in range(p.NUM_MOTORS)]
            self._active = []

    def _effective(self, cmds):
        """Stamp the client's proto / can_id onto each slot."""
        with self._lock:
            return [dataclasses.replace(c, proto=self._proto[i], can_id=self._can_id[i])
                    for i, c in enumerate(cmds)]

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
        if s.flags & p.FLAG_PROTO_REJECTED:
            self._force_off()
            raise ProtocolRejected("the board rejected a proto/can_id change (use set_protocol(), "
                                   "which turns the slot OFF first)")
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

    def _obs(self, s, age):
        m = s.motors
        return Obs([x.position for x in m], [x.velocity for x in m], [x.torque for x in m],
                   [x.temperature_c for x in m], [x.status for x in m], [x.faults for x in m],
                   list(self._proto), s.flags, age, s)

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
            cmds = self._effective(cmds)
            s = None
            with self._io:
                self._seq += 1
                try:
                    self._sock.sendto(p.pack_command(
                        self._seq, int((time.monotonic() - self._t0) * 1e6), cmds), self.addr)
                    self.sent += 1
                    s = p.unpack_state(self._sock.recvfrom(2048)[0])
                except (socket.timeout, ValueError, OSError):
                    self.lost += 1
            with self._cond:
                if s is not None:
                    self._state, self._state_t = s, time.monotonic()
                    if s.flags & p.FLAG_PROTO_REJECTED:
                        self.proto_rejections += 1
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
    ap = argparse.ArgumentParser(description="small demo: sine on one slot, protocol MIT")
    ap.add_argument("--board", default=p.BOARD_IP)
    ap.add_argument("--port", type=int, default=p.BOARD_PORT)
    ap.add_argument("--slot", type=int, default=0)
    ap.add_argument("--amp", type=float, default=0.1)
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--private", action="store_true", help="use the private protocol instead of MIT")
    a = ap.parse_args()
    proto = p.PROTO_RS_PRIVATE if a.private else p.PROTO_MIT
    with MegaCanClient(a.board, a.port, proto=proto, check_slots=[a.slot]) as mc:
        print("protocol per slot:", [PROTO_NAMES[x] for x in mc.observe().proto])
        t0 = time.monotonic()
        centre = mc.observe().position[a.slot]
        last_print = -1.0
        while (t := time.monotonic() - t0) < a.seconds:
            ramp = min(1.0, t / 2.0)
            o = mc.step(p_des=centre + ramp * a.amp * math.sin(2 * math.pi * 0.25 * t),
                        kp=5.0, kd=1.0, active=[a.slot])
            time.sleep(0.02)
            if t - last_print >= 1.0:
                last_print = t
                print(f"t={t:4.1f} pos={o.position[a.slot]:+.3f} tau={o.torque[a.slot]:+.2f} "
                      f"T={o.temperature[a.slot]:.0f}C lost={mc.lost}")
        print("done; motors left OFF")
