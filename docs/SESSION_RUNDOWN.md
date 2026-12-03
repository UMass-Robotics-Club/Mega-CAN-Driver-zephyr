# MEGA-CAN (GIGE) bring-up: full session rundown

One Claude Code session, spread over several bench days (system clock: **2026-11-10 → 2026-11-13**).
Everything done, in order, with what was found. Detail and command outputs live in
`BRINGUP_SESSION_NOTES.md` (sections 1–12); this file is the narrative.

---

## TL;DR

- **Software is fully set up** on this laptop: Zephyr + SDK + venv, team CAN patch, phyprobe and ethtest built.
- **Board 1 is dead:** it developed a rail-to-GND short (OCP trip, ~0 Ω).
- **Board 2:** power is good, the 24 MHz MCU clock is good, phyprobe flashed once, and then **nothing visible ever ran**.
  The UART is silent (J4-41 at 0 V), there's no Ethernet link, and every SWD access returns **FAULT ACK**.
- **Leading theory:** a Zephyr PIC32CZ **clock-driver bug** switches the CPU clock (GCLK0) to a DPLL0 that isn't running, which stalls the core and bus.
- **The Raspberry Pi Debug Probe can't recover it:** it has **no nRESET**, so the DFP's reset-extension "park" can't run.
  Four manual parks (SW1 + SWCLK held low) all failed.
- **Next:** an nRESET-capable probe (PICkit 5 / J-Link / Atmel-ICE), read the clock registers, then flash `clockdiag/` (DFLL48 diagnostic).

---

## 1. Day 1: software setup (system date 2026-11-10)

### 1.1 Found the plan
- Read `C:\Users\jonny\Projects\bringup.md` (the run sheet, also in the repo as `BRINGUP_RUNSHEET.md`):
  flash `phyprobe` over SWD, get a 1 Gbps link from the KSZ9031 PHY, then ping with `ethtest`.
- Read the repo docs: `README.md`, `STATUS.md`, `flash.py`, `requirements.txt`, `ON_BOARD_TESTING.md`.

### 1.2 Discovered the laptop had no toolchain
- `C:\zephyr` didn't exist. There was no `west`, `pyocd`, CMake, Ninja or SDK; Python was only the Windows Store build.

### 1.3 Installed tools (winget)
- CMake 4.4.4, Ninja 1.13.2, gperf 3.1, dtc 1.6.1, 7-Zip 26.06, PuTTY 0.85.
- Wget failed to install. It isn't needed.

### 1.4 Built the Zephyr workspace
- `python -m venv C:\zephyr\.venv`, `pip install west`, `west init C:\zephyr`.
- **Pinned the Zephyr version by blob hash:** no version is recorded anywhere, so I matched the patch's
  `index` lines (e.g. `drivers/can/CMakeLists.txt` = `e32ad6a2eb1`) against Zephyr history.
  All four base files match at **`63fe68c`** (v4.4.0-14514). `git apply --check` was clean there; it doesn't apply to current main.
- Created branch **`mega-can`**, applied `zephyr-can-patch.diff` (CRLF whitespace warnings only), and committed it.
- Module filter: `-.*,+cmsis,+cmsis_6,+hal_microchip,+mbedtls`, then `west update`.
- `pip install -r zephyr/scripts/requirements-base.txt`, then `pyocd==0.45.1` and `libusb-package`.
- **Zephyr SDK 1.0.1**, ARM toolchain only, in `C:\Users\jonny\zephyr-sdk-1.0.1`.
  `west sdk install` failed with "7z not on PATH"; fixed by adding 7-Zip to the user PATH and rerunning `setup.cmd /t arm-zephyr-eabi /c`.

### 1.5 Builds
- **phyprobe: 26,372 B FLASH**, the same as `STATUS.md`.
- **ethtest: 165,812 B FLASH**, also matching. Its one warning is the known test RNG.
- pyOCD finds target `pic32cz8110ca80208` in the repo's DFP pack, and `flash.py`'s imports load.

### 1.6 Docs
- Added a "DONE" note plus the PATH line (`$env:Path = "C:\zephyr\.venv\Scripts;$env:Path"`) to `bringup.md` step 0.
- Laptop hub Ethernet = **"Ethernet 3"** (Realtek USB GbE).

---

## 2. Day 1: board 1 (failed)

| Step | What happened |
|---|---|
| Probe | Raspberry Pi Debug Probe (CMSIS-DAP) seen; UART = **COM5** |
| SWD, board unpowered | `No ACK` (expected) |
| Power-up | User reported ".7 A". I flagged it as a stop condition (10× expected); it was actually **0.07 A** (70 mA, normal) |
| SWD, powered | `Unexpected ACK '0'` = SWDIO held low. Suspected SD/SC swapped |
| After swapping the SD/SC wires | `No ACK` |
| Next power-up | **OCP trip on every power-up**, bare board |
| Unpowered resistance check | Rails read **~0 Ω to GND**: a real short |
| Cause discussion | Powering at **P8 (the 5 V rail)** bypasses D2 (reverse-polarity protection) and U7; `ON_BOARD_TESTING.md` §2 says to power via **J3 at 12 V**. I should have caught that conflict in the run sheet. Also flagged a possible grabber slip on 1.27 mm J2 (pin 1 VTref next to pin 3 GND) |
| Outcome | **Board 1 halted.** Results recorded in `bringup.md` |

---

## 3. Day 2: board 2, SWD and flash (system date 2026-11-12)

| Step | Command | Result |
|---|---|---|
| Probe | `pyocd list` | Raspberry Pi Debug Probe `E665D0C59B9E5425` |
| Step 3 SWD | `pyocd commander -t pic32cz8110ca80208 --pack ... -c status -c "read32 0xE000ED00"` | **PASS**: `411fc272` (Cortex-M7 r1p2), core "Sleeping" |
| Step 4 flash | `python flash.py phyprobe\build\zephyr\zephyr.hex` | **PASS**: `[flash] done.` |
| UART capture (150 s, COM5) | PowerShell SerialPort reader | **0 bytes** |
| Step 5 link | `Get-NetAdapter -Name "Ethernet 3"` | `Disconnected 0 bps` |
| Attach without halting | pack target | `FAULT ACK @ 0x44000100` (DebugPortStart) |
| Attach, generic target | `-t cortex_m -M attach` | "No cores were discovered" |

- **Supply at 4.4 V into P8:** C11 sits at about 3.9 V (back-fed through U7), and the 5 V rail at 4.4 V is below the CAN transceivers' usual 4.5 V minimum,
  so **CAN and motors are out of scope**. Ethernet is unaffected.
- **Dispute on `$p.Open()`:** the user said my COM5 script never called `$p.Open()`. Every script did call it, and
  `ReadExisting()` on a closed port throws rather than returning empty. I added `DtrEnable = $false` (**this was the bug: the Pi Debug Probe drops UART data without DTR, see BRINGUP_SESSION_NOTES.md 2026-11-18**) and an explicit `IsOpen` check anyway: `port open: True`.
- **One run was at 4.0 V** instead of 4.4 V by mistake; it was retested at 4.4 V.
- **Created `BRINGUP_SESSION_NOTES.md`**, a command reference covering every step: command, actual output, expected output.

---

## 4. Day 3: board 2 deep diagnosis (system date 2026-11-13)

### 4.1 Wiring and laptop-side checks (from software)
- **UART pins:** J4-41 = EXT_SERCOM0_0 = PC0 = SERCOM0 PAD0 = **TX**, and J4-47 = EXT_SERCOM0_3 = PC3 = **RX**, both matching `mega_can-pinctrl.dtsi`.
- **Probe USB:** `CMSIS-DAP v2 Interface` and `USB Serial Device (COM5)` both OK, same probe.
- **Laptop Ethernet:** **RTL8153** (`0BDA:8153`) gigabit. Autonegotiation on, EEE and Green Ethernet off, driver 1153.15.20.327.
  It has **never received a byte**, so the port is **not proven** against a known-good partner.

### 4.2 Watcher
- Wrote **`bench\bringup_watch.ps1`**: logs COM5 and Ethernet 3 together, timestamped, and summarises as GIGABIT / 100 Mbps / NO LINK, with received bytes.
- Run 1, SWD connected: 0 UART bytes, NO LINK.
- Run 2, **SWD (D cable) unplugged**, power-cycled during the run: 0 bytes, NO LINK. **The debugger holding the boot ROM is ruled out.**
- Run 3, after the user measured **nRESET 3.4 V, TP7 1.80 V, P7 3.42 V**: 0 bytes, NO LINK.

### 4.3 SWD root-cause analysis
- Extracted `Microchip.PIC32CZ-CA80_DFP.pdsc`. pyOCD's `DebugPortStart` runs `ResetToPark`, which has two halves:
  - **`ResetExtension`:** drives **nRESET** low, holds SWCLK low, releases nRESET. That parks the CPU (`DSU STATUSA.CRSTEXT`).
  - **`ExitResetExtension`:** reads `DSU_STATUSA` @ **0x44000100**, clears CRSTEXT, sends `DEBUGGER_CMD_EXIT` to the boot ROM, waits for BOOTOK, halts.
- **The Raspberry Pi Debug Probe has no nRESET**, so the park never happens.
- Tried:
  - SWD clock 2 MHz → 10 kHz
  - `connect_mode=attach`
  - `pack.debug_sequences.disabled_sequences=DebugPortStart`
  - generic `cortex_m` target

  All gave FAULT ACK, or "No cores" with both AP ROM tables (0x44001fd0, 0xe00fffd0) faulting.
- Wrote **`bench\catch_boot.ps1`**: retries the connect, and on success dumps the core, fault and clock registers. About 120 attempts across a
  power-cycle went straight from `No ACK` (board off) to `FAULT ACK` (board on), with no window caught.
- Wrote **`bench\hold_swclk_low.py`**: drives SWCLK low through CMSIS-DAP `DAP_SWJ_Pins` to stand in for the missing nRESET.
  It first crashed (`probe.open()` needs a session); fixed with `Session(probe, auto_open=False)`.
  The first run gave `No ACK` (board most likely off).
- Final check with the board on: back to FAULT ACK.
- Wrote a **full rundown for the other chat** (it's in the conversation and in notes section 11).

### 4.4 Oscilloscope (Siglent SDS1202X-E)
- It enumerated as `USB\VID_F4ED&PID_EE3A\SDS1EDEC5R3663` with **no driver** (status Error).
- Installed **Zadig 2.9.788** (winget) and launched it; the user set **WinUSB**. Created venv **`C:\zephyr\.scope-venv`**
  (pyvisa 1.16.2, pyvisa-py, pyusb, libusb-package, numpy).
- `*IDN?` → `Siglent Technologies,SDS1202X-E,SDS1EDEC5R3663,1.3.26`.
- Wrote **`bench\scope.py`** (`idn`, `clock`, `uart`), plus ad-hoc scripts for screenshots (SCDP → PNG) and waveform reads.
- **CH1 readings were wrong at first** (flat 6.6 V / 9.85 V, "no clock"). Screenshots showed the trace off-screen.
  Cause: **the probe was on x1 and the scope on x10**.
- **Measurement 1, U1 OUT** (user's "pad 4" = schematic **pin 3**, net **A11_PD1_XIN**; pins 1 and 4 are 3.3 V):
  **24.000 MHz, 49.5 % duty, mean 1.65 V**. The pk-pk of 1.32 V and rise of 11 ns are limited by the x1 probe's bandwidth.
  **The 24 MHz reference is good.** Saved `bench\scope_shots\01_pad4_24MHz_x1_20ns.png` (and `00_pad4_wrong_attn_x10.png`).
- **CH2 on J4-41: 0 V flat.** SERCOM0 TX is never configured; it would idle at about 3.3 V.

### 4.5 Software review of the clock path
- **Board vs Curiosity Ultra:**
  - `mega_can`: 24 MHz **external clock**, REFDIV 4.
  - Curiosity Ultra: 12 MHz crystal, REFDIV 2.
  - Both: PFD 6 MHz, FBDIV 160 → VCO 960 MHz, OUTDIV 4 → **240 MHz**, BWSEL 4–10 MHz.

  Same operating point. The datasheet ranges were **not checked**, and no flash wait-state code exists for either board.
- **Driver bug** (`drivers/clock_control/clock_control_mchp_pic32cz_ca.c`):
  - `clock_on_dpll_out()` line 346 marks `DPLL0_CLKOUT0` as on **before** the PLL0LOCK wait (line 319).
  - If XOSCRDY fails (line 1367) or ADDVREGRDY fails (line 1572), line 1635 marks it on **without the PLL ever being enabled**.
  - On init pass 2 (line 1957), `clock_gclkgen_init()` writes `GENCTRL[0].SRC = DPLL0_CLKOUT0` (line 1749), so **the CPU and bus clock stop**.
  - Also: the `MCLK_CLKDIV` write is commented out ("system halts", line 1801).
- **Suspect failing step:** XOSCRDY in external-clock mode, or ADDVREGRDY.

### 4.6 Manual reset-park attempts (SW1 drives nRESET)
| # | Sequence | Result |
|---|---|---|
| 1 | SWCLK hold 60 s, SW1 press/release | FAULT ACK @ 0x44000100; SW1 timing unclear |
| 2 | Hold 40 s, SW1 during it | FAULT ACK (14 tries) |
| 3 | SW1 held → hold started → "release" cue → connect | FAULT ACK (15 tries); **timing ruled out** |
| 4 | With scope (CH1 = J2-10, CH2 = J2-4, 5 s/div single, trigger CH1 falling 1.5 V, delay −30 s) | Scope **triggered on the SW1 press**, so nRESET falls. Hold 03:12:38.9 → 03:13:23.8; gap to connect 71 ms + ~1 s pyOCD start-up. Connect FAULT ACK (13 tries). **Capture lost to an AUTOSET press** on the scope, so SWCLK-low at the pin is **not verified**. `02_park_nreset_swclk.png` is the post-AUTOSET screen |

Against the user's decision table: nRESET drop confirmed, SWCLK low only probe-reported, still FAULT → **nRESET-capable probe**.

### 4.7 Diagnostic firmware
- Wrote **`clockdiag/`** (CMakeLists, prj.conf, app.overlay, src/main.c):
  - The overlay moves gclkgen0/1/2 to **`dfll48m`**, so the CPU and UART run from the internal 48 MHz DFLL.
  - `main()` prints `OSCCTRL_STATUS` (decoded), `XOSCCTRLA`, `PLL0CTRL`, `GENCTRL[0..2]`, `MCLK_CLKDIV`, `SUPC_STATUS`/`VREGCTRL` every 2 s, and toggles led0 (PB31 = D6).
  - Checked that `dfll48m-en` defaults to 1, so the DFLL is flagged on in pass 1.
- **The build failed** (background, exit 1). The error was **not read**: the user stopped the rebuild before the bench closed. **Not flashed.**

### 4.8 Corrections made during the session
- **LED:** I earlier dropped the LED check and wrote "no LED, PB31 = USB1_VBUS_EN" (from `V2_LESSONS_LEARNED.md` D4 / `GIGE_V2_BASE.md`).
  **Wrong:** per the built PCB, **D6 (EXT_STAT_LED) on PB31 is the MCU status LED**. Corrected in the notes (section 7);
  the two other files **still carry the wrong claim**.
- **Current:** about 0.15 A steady at 4.0–4.4 V is normal with the PHY out of reset; 29 mA was the PHY held in reset.
- **Scope probes:** x1, not x10.

---

## 5. Files created or changed

| File | What |
|---|---|
| `C:\Users\jonny\Projects\bringup.md` | step 0 "DONE" + PATH note; results rows for board 1 |
| `BRINGUP_SESSION_NOTES.md` | full command reference + results log + §11 research + §12 end-of-session |
| `SESSION_RUNDOWN.md` | this file |
| `bench\bringup_watch.ps1` | UART + Ethernet watcher |
| `bench\catch_boot.ps1` | SWD retry + register dump |
| `bench\hold_swclk_low.py` | SWCLK-low park helper |
| `bench\scope.py` | Siglent SCPI control |
| `bench\scope_shots\00_*.png, 01_*.png, 02_*.png, _setup*.png` | scope screenshots |
| `clockdiag\` | DFLL48 diagnostic app (does not build yet) |
| `C:\zephyr\` | workspace, branch `mega-can` with the patch committed |
| `C:\zephyr\.venv`, `C:\zephyr\.scope-venv` | Python envs |
| Installed | CMake, Ninja, gperf, dtc, 7-Zip, PuTTY, Zadig, Zephyr SDK 1.0.1; 7-Zip added to the user PATH; WinUSB on the scope |

## 6. Not done / open

- U5 (PHY 25 MHz) not measured.
- Laptop Ethernet port not proven on a router.
- SWCLK-low at J2-4 not scope-verified.
- `clockdiag` build error not investigated; nothing new flashed.
- Known-good `bringup/` from the pre-2026-09-28 commit (worktree) not built.
- Wrong LED claim still in `V2_LESSONS_LEARNED.md` and `GIGE_V2_BASE.md`.
- Datasheet PLL ranges (PFD/VCO) not verified.
- Driver fix (11.5 in the notes) not written.

## 7. Next session

1. Get a debugger **with nRESET** on J2-10 and connect normally.
2. Read the clock and fault registers **before erasing** (notes §11.4).
3. Fix the `clockdiag` build, flash it, and watch the UART plus D6.
4. Fix the failing clock step and the driver bug; then phyprobe → ethtest (1 Gbps, ping, `net stats`).
5. U5 25 MHz, laptop port on a router.

**Supply output OFF before removing any grabbers.**
