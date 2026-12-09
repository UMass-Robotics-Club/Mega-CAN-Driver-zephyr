# MCAN v4: add MIT protocol support (change list, corrected 2026-12-09)

Repo: `Mega-CAN-Driver-zephyr`. Scope and background are in the repo docs; this file lists
**only what changes**. Corrected after checking the first draft against the code, Sid's `mit`
branch and the ROBSTRIDE 02 manual (§4.1.9, §4.1.12, §5.10, ch. 6). Changes from the first
draft are marked **[fixed]**.

**Goal:** each motor can be driven by either the **Robstride private protocol** (29-bit IDs,
today) or the **MIT protocol** (11-bit IDs), chosen per motor from the Jetson. The UDP link
stays MCAN over UDP. Packet **sizes do not change** (command 112 B, state 268 B).

---

## 0. Before changing anything
1. **[fixed]** Work on a **new local branch off `main`** (`mcan-v4-mit`). Do **not** build on
   Sid's `origin/mit`: it is 7 commits behind `main` and contradicts this plan (state grows to
   284 B, MIT velocity ±44, fault/mode bits read from feedback byte 6, `PROTOCOL_MIT = 2` in the
   UDP packet). Use it only as a reference.
2. Read: `udp_protocol/protocol.py`, `app/src/proto.h`, `app/src/robstride.{c,h}`,
   `app/src/motors.{c,h}`, `app/src/main.c`, `app/tests/*`, `udp_protocol/fake_board.py`.
3. Baseline before editing (2026-12-08, `main`): `test_robstride` pass, `crosscheck_proto.py`
   pass both ways, `protocol.py` asserts pass (v3, 112/268).
   **[fixed]** On Windows there is no `make`; use `mingw32-make -C app/tests PYTHON=python`.
   **[fixed]** `protocol.py` had no self-test, only import-time asserts: v4 adds one
   (`python udp_protocol/protocol.py`).

**Change order (repo rule): `protocol.py` → `proto.h` → asserts → tests.**

---

## 1. `udp_protocol/protocol.py` (source of truth)
- `VERSION = 4`. v3 packets are rejected (`unpack_command` raises; firmware sets
  `FLAG_BAD_PACKET`).
- **Command motor slot**, still **24 B** (command still **112 B**), uses the 3 old pad bytes:
  - old: `<B3xfffff` = mode, pad[3], p_des, v_des, kp, kd, tau_ff
  - new: `<BBBxfffff` = **mode, proto, can_id, pad**, p_des, v_des, kp, kd, tau_ff
  - `proto`: `PROTO_RS_PRIVATE = 0`, `PROTO_MIT = 1`. (These are the UDP values. The motor's
    own F_CMD numbering is different: 0 private, 1 CANopen, 2 MIT. Keep them apart.)
  - `can_id`: the motor's CAN ID. `0` = "board default" (0x7F on the real board).
  - **[fixed]** In Python, `proto` and `can_id` are added at the **end** of `MotorCommand`, so
    every existing keyword/positional caller keeps working; only the wire order changes.
- **State packet:** no layout change (268 B). `can_id` is already in the motor slot.
- **Per-protocol limits** (constants; `limits(proto)` and `clamp_command(c)` helpers; the board
  clamps too):

  | | Private | MIT |
  |---|---|---|
  | position | ±4π rad (16-bit) | ±12.57 rad (16-bit) |
  | velocity | **±44 rad/s** | **±33 rad/s** (12-bit) |
  | Kp | 0–500 | 0–500 (12-bit) |
  | Kd | 0–5 | 0–5 (12-bit) |
  | torque | ±17 N·m | ±17 N·m (12-bit) |

- **Protocol / ID change rule [fixed: made precise]:** a change of `proto` or `can_id` for a
  slot is accepted only when **both** the mode the board is currently applying to that slot
  **and** the incoming mode are `OFF`. Otherwise the board keeps the old values, **forces that
  slot OFF for this tick**, and sets `FLAG_PROTO_REJECTED = 1 << 2` in the reply. An unknown
  `proto` value (> 1) is rejected the same way. A watchdog trip does not reset `proto`/`can_id`.
  At boot every slot is private, `can_id` 0x7F. The normal arming packet (all OFF) is where the
  Jetson sets them.
- Size/offset asserts unchanged; docstrings, README and example client updated.

## 2. `app/src/proto.h` (mirror)
- `proto_cmd_motor`: `uint8_t mode, proto, can_id, pad;` then the 5 floats.
- `PROTO_VERSION 4`, `PROTO_RS_PRIVATE 0`, `PROTO_MIT 1`, `PROTO_FLAG_PROTO_REJECTED (1U << 2)`.
- **[fixed]** `proto_command_header_ok()` moves here (pure C) from `main.c`, so the PC test can
  prove a v3 packet is rejected.
- Keep **every** `_Static_assert`: sizes 16/24/112/20/4/12/20/12/268, offsets 24/104/128/176/256.

## 3. New driver: `app/src/mit.{c,h}` (pure C, no Zephyr, like `robstride.c`)
**Frame (manual ch. 6):** standard **11-bit** ID, bits 10–8 = mode type, bits 7–0 = motor ID;
8 data bytes; 1 Mbit/s.

**[fixed] Mode-type values:** the manual does show them, indirectly: Commands 1–9 put the plain
motor ID in bits 10–0 (so mode type **0**), Command 10 (position) uses **1**, Command 11
(velocity) uses **2**. Named constants, still marked `/* VERIFY ON BENCH */`.

| Command | Data |
|---|---|
| Enable (Cmd 1) | `FF FF FF FF FF FF FF FC` |
| Stop (Cmd 2) | `FF FF FF FF FF FF FF FD` |
| Set zero (Cmd 4) | `FF FF FF FF FF FF FF FE` |
| Control (Cmd 3) | angle u16 → ±12.57 in B0–1 (B0 high); vel u12 → ±33 in B2, B3[7:4]; Kp u12 0..500 in B3[3:0], B4; Kd u12 0..5 in B5, B6[7:4]; torque u12 → ±17 in B6[3:0], B7 |
| Clear faults (Cmd 5) | `FF FF FF FF FF FF FF FB` |
| Read faults (Cmd 5) | `FF FF FF FF FF FF 00 FB` |
| Switch protocol (Cmd 8) | `FF FF FF FF FF FF F_CMD FD`, F_CMD 0 = private (power cycle to take effect) |

**[fixed] Byte 6 hazard:** Stop is Cmd 8 with byte 6 = `FF`; Enable is Cmd 6 (set operation
mode) with byte 6 = `FF`. One wrong byte turns a Stop into a protocol switch. The tests pin
byte 6 = `0xFF` for Enable, Stop, Zero and Clear.

**Parsers:**
- Response 1 (feedback), sent with the **host ID** as its 11-bit ID: B0 = motor ID; B1–2 angle
  u16; B3 + B4[7:4] vel u12 (±33); B4[3:0] + B5 torque u12 (±17); B6–7 temperature ×10
  (assumed big-endian signed, like the private protocol: VERIFY). **No fault or mode bits.**
- Cmd 5 fault response: B0 = motor ID, B1–4 = fault word (assumed little-endian: VERIFY).
  **[fixed]** Its data cannot be told apart from Response 1, so the board only reads a reply as
  a fault response on the tick it sent the fault read.

**Scaling:** same clamp approach as `rs_float_to_u16` (NaN → minimum), plus a 12-bit version
(full scale 4095; the manual writes "0~4096": VERIFY).

**[fixed] Fault mapping** (Cmd 5 word → existing 6 state bits; lossy, documented):

| MIT bit | Meaning | State bit |
|---|---|---|
| 0 | over-temperature | `FAULT_OVERTEMP` |
| 2 | undervoltage | `FAULT_UNDERVOLTAGE` |
| 4, 5, 16 | phase current overcurrent (type-21 table) | `FAULT_OVERCURRENT` |
| 7 | encoder not calibrated | `FAULT_UNCALIBRATED` |
| 14 | stall / I²t overload | `FAULT_OVERLOAD` |
| 1, 3, 8, 9, others | driver IC, overvoltage, HW ID, position init | no bit; status = FAULT |

Any non-zero fault word makes the motor's status `MOTOR_FAULT`, even when no bit maps.

## 4. Robstride private side: `robstride.{c,h}`
- `rs_build_set_protocol(host, motor, f_cmd)`: **type 25 (0x19)**, data
  `01 02 03 04 05 06 F_CMD 00`, `F_CMD`: 0 private, 1 CANopen, 2 MIT. Needs a power cycle.
- **[fixed]** `rs_build_save(host, motor)`: **type 22 (0x16)**, data `01 02 … 08`. Needed so
  CAN_TIMEOUT survives into MIT mode (§8).
- Nothing else changes.

## 5. `app/src/motors.{c,h}`, `main.c`
- Per motor: `proto`, `can_id`. Build/parse dispatch to `robstride.c` or `mit.c`.
- **CAN RX filters:** keep the extended filter (private feedback, ID bits 7–0 = host) and add a
  **standard-ID filter**. **[fixed]** The MIT host ID the motor answers with is not documented
  (Cmd 9 changes it), so the standard filter accepts every 11-bit ID on that bus and the code
  matches on B0 = motor ID, ignoring frames whose ID equals the motor ID (Response 2, MCU UID).
  Fine while there is one motor per bus. VERIFY the actual host ID and tighten later.
- TX: standard-ID frames (no `CAN_FRAME_IDE`) for MIT.
- **Clamp per protocol** (velocity ±33 for MIT), plus the existing per-slot joint limits.
- **[fixed] Fault polling (MIT):** every 20th tick per MIT motor (10 Hz at 200 packets/s,
  staggered by slot), that motor's frame is a Cmd 5 fault read instead of its normal frame.
  Assumes an MIT motor keeps its last Cmd 3 setpoint for one tick: VERIFY.
- Watchdog (50 ms, stop all) and arming (all-OFF first) work for both; MIT motors get the MIT
  stop (`…FF FD`).
- **SET_ZERO:** MIT feedback has no run/reset mode, so "not running" = the board has sent a
  stop since the last enable.
- **The board never sends type 25, Cmd 8 or type 22 on its own.** Only a separate, explicit
  bench tool does (builders are here and tested; the tool is a follow-up).
- **[fixed] Boot:** the board does not know a motor's protocol until the first command, so it
  starts every slot as private and still writes CAN_TIMEOUT (0x7028) with type 18. A motor
  already in MIT mode ignores that frame (logs "no answer"); that is expected.
- **[fixed] One protocol per bus:** cannot be violated with the current wiring (motor *i* is
  the only motor on can*i*). No runtime check; revisit if a bus ever carries two motors.

## 6. Tests (all must pass)
- `app/tests/test_mit.c`: every builder vs hand-written bytes from ch. 6; byte 6 pinned for
  Stop/Enable/Zero/Clear; feedback parse of a known frame; fault-response parse and mapping;
  clamping (NaN, out of range); 12-bit packing edges (0, 4095, midpoint).
- `test_robstride.c`: `rs_build_set_protocol` and `rs_build_save`.
- `test_proto.c` + `crosscheck_proto.py`: `mode/proto/can_id` round-trip Python → C; a v3
  packet is rejected by `proto_command_header_ok()` and by `unpack_command`.
- `protocol.py` self-test: sizes, v4 round trip, v3 rejection, per-protocol clamp.
- Fake board: accepts v4, applies the OFF-only change rule with `FLAG_PROTO_REJECTED`, clamps
  per protocol, echoes `can_id` (state has no `proto` field).
- **[fixed]** `mega_can.hpp` and `shoemass_hardware_bridge` are **not in this repo**
  (`app/ethernet_message.hpp` is an unrelated old draft). Their owners must add `proto` and
  `can_id` at bytes 1–2 of each command slot and send version 4.

## 7. Done when
- [ ] `mingw32-make -C app/tests PYTHON=python` passes, and `python udp_protocol/protocol.py`
      passes.
- [ ] `west build -b mega_can app` builds with no new warnings; packet sizes unchanged.
- [ ] Cross-check passes both ways.
- [ ] `docs/STATUS.md` note: v4 fields, per-protocol limits, unverified items, MIT ID constants.

## 8. Unverified (bench, not code)
- **Recovery first:** Cmd 8 `F_CMD = 0` + power cycle returns a motor to private. Test this
  before anything else on a motor you can also reach with the Robstride host tool.
- **[fixed] CAN_TIMEOUT:** the working index is **0x7028** (single-parameter list, types 17/18),
  not 0x200C (0x200C read back 0 on 2026-12-02). MIT has no parameter-write command, so before
  switching a motor to MIT: write 0x7028 in private mode, **save with type 22**, power-cycle,
  read it back, then switch. Then check whether it still fires in MIT mode.
- MIT mode-type values in ID bits 10–8 (0 for Cmds 1–9, 1 position, 2 velocity).
- MIT host ID that Response 1 is sent with (default unknown; Cmd 9 sets it).
- Byte order of the MIT temperature field and of the Cmd 5 fault word.
- 12-bit full scale: 4095 vs the manual's "4096".
- Whether an MIT motor holds its last Cmd 3 setpoint across a tick spent on a fault read.
