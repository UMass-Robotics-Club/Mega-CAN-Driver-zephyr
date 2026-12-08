# mega_can_client: Jetson-side interface to the Mega-CAN board

`mega_can_client.py` is the Python class a control program (for example a reinforcement
learning policy) uses to talk to the Mega-CAN board. The policy sends motor targets and
gets the latest motor readings back. The client handles the UDP link, packet numbering,
arming, keep-alive and failure handling.

```
Jetson                                              Mega-CAN board
policy -> MegaCanClient -> protocol.py ==UDP==>     firmware -> CAN -> 4 Robstride 02 motors
policy <- Obs           <- protocol.py <==UDP==     (state packets: one per command)
```

The client sends **floats** (position, velocity, gains, torque in SI units). It never sends
raw CAN bytes. The board converts the floats to MIT-protocol frames, clamps them to the
motor limits and the per-joint soft limits, and enforces arming and the watchdog.

## Requirements

- `mega_can_client.py` and **`protocol.py` (v4)** in the same folder. A v3 `protocol.py` is
  rejected by the board.
- Python 3.8+, no other packages.
- Network: the Jetson's Ethernet interface at `192.168.10.1/24`. The board is at
  `192.168.10.2`, UDP port `5000` (the defaults in `protocol.py`).

## Quick start

```python
from mega_can_client import MegaCanClient

with MegaCanClient("192.168.10.2") as mc:        # opens the socket and arms the board
    obs = mc.step(p_des=[0, 0, 3.3, 0], kp=15, kd=1.5, active=[2])
    print(obs.position, obs.torque, obs.status)
# leaving the with-block commands every motor OFF
```

Torque-only control (no position target): leave `kp` and `kd` out. They default to 0.

```python
obs = mc.step(tau_ff=[0, 0, 0.5, 0], active=[2])
```

Try it on one computer, with no hardware:

```
python fake_board.py --host 127.0.0.1
python mega_can_client.py --board 127.0.0.1 --slot 0
```

The demo takes `--board`, `--port`, `--slot`, `--amp` (rad) and `--seconds`. If you start the
fake board on a different port, pass the same `--port` to the demo.

## How it works

`start()` opens a UDP socket and starts a background thread. The thread sends one command
packet every `1 / rate_hz` seconds (200 Hz by default) and reads the state packet the board
sends back for each one. `step()` does not send anything itself: it replaces the targets the
thread is sending, waits briefly, and returns the newest state.

This is why a slow policy is safe. The board turns all motors off after 50 ms without a
command. The thread keeps resending the last targets, so the board stays alive however long
your policy takes between steps. If the whole program dies, the board's watchdog stops the
motors within 50 ms.

Other things the client does for you:
- **Sequence numbers.** The board drops any packet whose number is not newer than the last.
  The thread numbers every packet, starting at 1 for each run.
- **Arming.** The board ignores `MODE_RUN` until it has received an all-OFF packet. The client
  starts with all motors OFF, and `start()` waits until the board answers and its watchdog
  flag is clear.
- **Failure handling.** `step()` checks every reply and raises an exception if something is
  wrong. Before raising, it commands every motor OFF.
- **Shutdown.** `close()` commands OFF, stops the thread and sends a few OFF packets directly.
  It is also registered to run when Python exits.

## API

### `MegaCanClient(board, port, rate_hz, max_age_s, recv_timeout_s)`

| Argument | Default | Meaning |
| --- | --- | --- |
| `board` | `192.168.10.2` | Board IP address |
| `port` | `5000` | Board UDP port |
| `rate_hz` | `200.0` | How often the thread sends a command packet |
| `max_age_s` | `0.1` | A state older than this counts as a lost link |
| `recv_timeout_s` | `0.01` | How long the thread waits for each reply |

Attributes: `sent` and `lost` count packets sent and replies not received.

### `start(timeout_s=2.0)` / `close()`

`start()` raises `LinkLost` if the board does not answer within `timeout_s`. The class is a
context manager: `with MegaCanClient(...) as mc:` calls `start()` and `close()`.

### `step(p_des, v_des, kp, kd, tau_ff, active, sync, check)` -> `Obs`

Sets the targets and returns the newest readings.

| Argument | Meaning |
| --- | --- |
| `p_des`, `v_des`, `kp`, `kd`, `tau_ff` | Scalar, or one value per motor (a list, tuple or numpy array of length 4). Default 0. Units: rad, rad/s, N·m. |
| `active` | Slots that run (`MODE_RUN`). Default: all four. Every other slot is commanded OFF. |
| `sync` | `True` (default): wait about two ticks (about 10 ms at 200 Hz) so the returned readings reflect your new targets. `False`: return immediately with whatever is newest. |
| `check` | `True` (default): raise the exceptions below. `False`: skip those checks (it still raises `LinkLost` if no state has ever been received). |

The motor computes `torque = kp * (p_des - position) + kd * (v_des - velocity) + tau_ff`.
A wrong number of values raises `ValueError`, as does an `active` slot outside 0..3.

### `step_commands(cmds, sync, check)` -> `Obs`

Same as `step()`, but takes a list of four `protocol.MotorCommand` objects, one per slot. Use
it when you need a different mode for each slot.

### `observe()` -> `Obs`

The latest readings, without changing the targets.

### `off(sync=True)` -> `Obs`

Commands every motor OFF.

### `clear_fault(slots=None)` and `set_zero(slots=None)`

Send a one-shot `CLEAR_FAULT` or `SET_ZERO` to the given slots (default all). The board acts
once, when the slot enters that mode, and the client holds it for a few ticks (5 for
`clear_fault`, 20 for `set_zero`). Afterwards each slot goes back to its last commanded state.
So call `off()` first. `set_zero` only takes effect on a stopped motor.

### `recover(timeout_s=3.0)` -> `Obs`

For use after an exception. Commands every motor OFF, waits for the board to answer with its
watchdog flag clear, clears latched faults on any faulted motor, and returns the readings.
Motion only resumes with your next `step()`. It raises `LinkLost` if the board does not
answer within `timeout_s`.

### `Obs`

| Field | Meaning |
| --- | --- |
| `position`, `velocity`, `torque`, `temperature` | Lists of four floats (rad, rad/s, N·m, °C) |
| `status` | Four ints: `protocol.MOTOR_OFF` 0, `MOTOR_RUNNING` 1, `MOTOR_FAULT` 2, `MOTOR_NO_REPLY` 3 |
| `faults` | Four fault words (see the limitation below) |
| `flags` | Board flags: `protocol.FLAG_WATCHDOG_TRIPPED`, `FLAG_BAD_PACKET` |
| `age_s` | Age of this state in seconds |
| `state` | The full `protocol.State`, including `feet`, `tof`, `power` and `buses` |

Use `numpy.array(obs.position)` etc. if you want arrays.

## Exceptions

All derive from `MegaCanError`. When `step()` raises one, every motor has already been
commanded OFF.

| Exception | Raised when | What to do |
| --- | --- | --- |
| `LinkLost` | No state packet for longer than `max_age_s`, or `start()` cannot reach the board | Check cable, IP and that the board app is running |
| `BoardWatchdog` | The board reports that its 50 ms watchdog tripped | `recover()` |
| `MotorFault` | An **active** motor is faulted or not answering. `e.slots` lists them, `e.state` is the state packet | Fix the cause (for example let a hot motor cool), then `recover()` |

Faults on motors you did not list in `active` do not raise. They are still visible in `obs`.

Typical policy loop:

```python
with MegaCanClient() as mc:
    obs = mc.observe()
    while running:
        targets = policy(to_vector(obs))
        try:
            obs = mc.step(p_des=targets, kp=15.0, kd=1.5)
        except MotorFault as e:
            print("fault:", e)
            obs = mc.recover()          # motors stay OFF until the next step()
        except (LinkLost, BoardWatchdog):
            obs = mc.recover()
```

## Things to know

- **One thread calls `step()`.** The client's own background thread is the only other user of
  the socket.
- **The board does the safety work.** Clamping to the motor limits (±12.57 rad, ±44 rad/s,
  Kp 0 to 500, Kd 0 to 5, ±17 N·m) and the per-joint soft limits live in the firmware, so the
  client does not repeat them. A policy can still command a large torque, so start with low
  gains.
- **Fault words read as 0 for now.** The firmware reports the fault flag and the motor status
  but does not yet read the 32-bit fault word, so `obs.faults` is 0 even when a motor is
  faulted. Use `obs.status`.
- **Feet, ToF and power** read as "no data" from the real board until that hardware is wired.
  The fake board simulates them.
- **Restarting a program** is fine: sequence numbers start at 1 again, and the board accepts
  that after its watchdog has tripped (50 ms of silence).
- **Rates.** `rate_hz` is how fast packets go out. Your policy can step slower than that
  freely. With `sync=True`, `step()` waits about two ticks, so it cannot run much faster than
  `rate_hz / 2`; with `sync=False` it returns immediately, and calling it faster than
  `rate_hz` just returns the same readings until the next reply.

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| `LinkLost` from `start()` against the fake board | Port mismatch: the fake board's `--port` must equal the client's `port` (default 5000) |
| `LinkLost` from `start()` on the real board | Wrong IP or interface address, cable, board app not running, or `protocol.py` is v3 and the board rejects every packet |
| `MotorFault` with `status=3` | The motor is not answering on CAN: unpowered, wrong CAN ID, or the motor is not set to the MIT protocol |
| `BoardWatchdog` right after `start()` | Normal after a long pause: call `recover()` |
| Windows asks about the firewall | Allow Python on the private network |
| `Address already in use` when starting the fake board | An earlier fake board is still running on that port |

## Tests

`client_selftest.py` runs the client against `fake_board.py` in-process, with no hardware, and
checks: connecting and arming, position tracking, torque-only control, a slow policy not
tripping the watchdog, motor-fault handling and recovery, a board watchdog trip and recovery,
and a clean shutdown (14 checks). Run it from the same folder:

```
python client_selftest.py
```

It has not been run against the real board or motors.
