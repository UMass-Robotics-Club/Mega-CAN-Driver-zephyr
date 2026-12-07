  # mega-can-fw — Zephyr workspace for the PIC32CZ CA80 custom board

  Custom Zephyr board **`mega_can`** (based on Microchip's `pic32cz_ca80_cult`)
  that sets up CAN 0 and 5 and a UART console on **SERCOM0** to allow for bridged testing.

  **Programming the board? Read [FLASHING_AND_DEBUG_GUIDE.md](docs/FLASHING_AND_DEBUG_GUIDE.md) first** (park the chip, then `python flash.py`; the old flash path silently corrupted the flash).

  **First time with the real board? Read [ON_BOARD_TESTING.md](docs/ON_BOARD_TESTING.md)** (power-up checks, bring-up order, known schematic items).

  ## Layout

  ```
  mega-can-fw/
  ├── zephyr/  modules/  ...         Zephyr + HAL (west workspace)
  ├── boards/microchip/mega_can/     the custom board definition
  │   └── mega_can-gmac.dtsi         Ethernet (MAC, PHY, clocks); included by Ethernet apps
  ├── module/                        Zephyr module: drivers Zephyr doesn't have yet
  │   └── drivers/ethernet/          PIC32CZ ETH (GMAC) driver, GMII + MII
  ├── bringup/                       CAN FD bridge hardware test (can0 <-> can5)
  ├── phyprobe/                      Ethernet PHY test: straps, MDIO scan, link speed
  ├── ethtest/                       Ethernet test: ping + UDP echo on port 7, net shell
  ├── app/                           the real gateway firmware (not started yet)
  ├── udp_protocol/                  Jetson <-> board UDP protocol (Python) + fake board
  ├── flash.py                       program the image (then power-cycle to run)
  └── docs/STATUS.md                      where the work stands
  ```

  ## Board: `mega_can`

  - SoC: `pic32cz8110ca80208` (Cortex-M7), same as the Curiosity Ultra.
  - **LED**: `led0` = **PB31**, active-high (`gpio-leds`).
  - **UART console**: **SERCOM0**, `TX = PC0` (PAD0), `RX = PC3` (PAD3), 115200 8N1.
    - Note: SERCOM USART TXD is fixed to PAD0 in hardware, so TX must be PC0.
      (The original request of "TX on C3" is not possible; see the pinctrl file.)
  - **Clock**: **external 24 MHz oscillator → DPLL0 → 240 MHz** CPU (verified
    ~241 MHz). The 24 MHz part is an *active* oscillator, so XOSC is in
    external-clock mode (`xosc-xtal-en = 0`).
    - The **SERCOM/UART is clocked from a divided DPLL** (`gclkgen1` =
      `pll0-clkout0 / 5 = 48 MHz`), not the raw 240 MHz `gclk0`. 240 MHz
      over-clocks the SERCOM (garbled output). Using the *already-running* DPLL
      (rather than a separate oscillator) also means the SERCOM clock is ready
      the instant SERCOM inits, which avoids a boot-time fault — see below.
  - **Timing**: uses real **`k_msleep()`** — the kernel timer works correctly
    when the app is booted normally (see "How this board boots").

  ## Setup Workspace

  ### venv
  First make a python virtual env 
  ```
  # Using normal python (Note uv will not work for zephyr!)
  python3 -m venv .venv
  ```

  Then activate it and install pyocd along with west (you can just use requirements.txt)
  ```
  source .venv/bin/activate
  pip install -r requirements.txt
  ```

  ### Zephyr
  To setup Zephyr follow the steps in the [Zephyr getting started guide](https://docs.zephyrproject.org/latest/develop/getting_started/index.html).

  Once you have done that, you will have to apply some diffs to get CAN working for our custom board. Run the following command to apply the diff file to your newly created Zephyr workspace:
  ```
  cd zephyr
  git apply ../zephyr-can-patch.diff
  ```

  Now Zephyr should be setup and ready to use!

  ## Build & run

  From the repo root, pick an app and give it its own build directory:
  ```
  west build -p always -b mega_can bringup  -d bringup/build
  west build -p always -b mega_can phyprobe -d phyprobe/build
  west build -p always -b mega_can ethtest  -d ethtest/build
  ./flash.py bringup/build/zephyr/zephyr.hex
  ```

  Then **power-cycle the board** to run it (see "How this board boots").

  Ethernet apps also load this repo's Zephyr module (`module/`) through
  `ZEPHYR_EXTRA_MODULES` in their `CMakeLists.txt`; no west manifest change is
  needed. See `module/README.md`.

  If `west` says "command not found" after the repo moved folders, the venv's
  scripts point at the old path: use `python -m west ...` / `.venv/bin/python
  flash.py ...`, or recreate the venv.


  ## How this board boots — IMPORTANT

  > **Update 2026-11-17 (V1 bring-up):** "programming works normally with the probe attached" is only true for a
  > **blank** chip, or with a probe that drives nRESET. With the Raspberry Pi Debug Probe on a chip that already
  > holds an app, SWD returns `FAULT ACK` unless the chip is parked first (`python bench\coldplug.py`), and the
  > old `flash.py` silently corrupted the flash (the chip erases 4 KiB but the DFP says 128 KiB). Use the new
  > `flash.py` (erase + verify) and read [FLASHING_AND_DEBUG_GUIDE.md](docs/FLASHING_AND_DEBUG_GUIDE.md).

  The **factory boot ROM halts at a `BKPT` when a debug probe is attached** (a
  hot-plug/debug feature: it hands control to the debugger instead of running the
  app). So:

  - **Programming** the image works normally with the probe attached
    (`./flash.py` / `west flash`) — pyOCD + the Microchip DFP pack.
  - **Running** the app requires a **clean power-cycle with the probe NOT holding
    the core**. On a normal power-on (no debugger halting it) the boot ROM
    launches the app in thread mode and everything works — LED blinks at 1 Hz
    via `k_msleep`, UART active.
  - Do **not** try to "run" the app by resuming it under the debugger: that
    inherits the boot ROM's halted/exception state, which masks interrupts
    (SysTick never fires) and makes `k_sleep` misbehave. This is a debugger
    artifact, **not** a real firmware bug — power-cycle and it runs correctly.

  Workflow:

  ```
  ./flash.py            # program (probe attached)
  # then power-cycle the board -> app runs
  screen /dev/cu.usbmodem102 115200   # (probe UART) watch heartbeats
  ```

  To debug interactively (breakpoints etc.), use `west debug` / gdb, which loads
  and runs the app under the debugger's control.

  ## Notes

  - `k_msleep()` / `k_sleep()` work correctly on a normal boot (verified: steady
    1 Hz blink from `k_msleep(500)`). Earlier "k_sleep broken" symptoms were
    entirely the debugger-halts-boot-ROM artifact above.
  - Keep peripheral clocks that are ready early: this board clocks the SERCOM
    from the already-running DPLL (`gclkgen1`) so nothing waits on a slow clock
    during init.


# Windows 11 Build Instructions

Custom Zephyr board **`mega_can`** (based on Microchip's `pic32cz_ca80_cult`)
that sets up CAN 0 and 5 and a UART console on **SERCOM0** to allow for bridged testing.

> **This copy of the README is written for Windows 11** (native Windows, PowerShell or `cmd.exe`).
> Only the setup, build, flash and serial-console steps differ from the Linux/macOS version.
> The board, boot and layout sections are unchanged.

**Programming the board? Read [FLASHING_AND_DEBUG_GUIDE.md](docs/FLASHING_AND_DEBUG_GUIDE.md) first** (park the chip, then `python flash.py`; the old flash path silently corrupted the flash).

**First time with the real board? Read [ON_BOARD_TESTING.md](docs/ON_BOARD_TESTING.md)** (power-up checks, bring-up order, known schematic items).

## Layout

```
mega-can-fw\
├── zephyr\  modules\  ...         Zephyr + HAL (west workspace)
├── boards\microchip\mega_can\     the custom board definition
│   └── mega_can-gmac.dtsi         Ethernet (MAC, PHY, clocks); included by Ethernet apps
├── module\                        Zephyr module: drivers Zephyr doesn't have yet
│   └── drivers\ethernet\          PIC32CZ ETH (GMAC) driver, GMII + MII
├── bringup\                       CAN FD bridge hardware test (can0 <-> can5)
├── phyprobe\                      Ethernet PHY test: straps, MDIO scan, link speed
├── ethtest\                       Ethernet test: ping + UDP echo on port 7, net shell
├── app\                           the real gateway firmware (not started yet)
├── udp_protocol\                  Jetson <-> board UDP protocol (Python) + fake board
├── flash.py                       program the image (then power-cycle to run)
└── docs\STATUS.md                 where the work stands
```

## Board: `mega_can`

- SoC: `pic32cz8110ca80208` (Cortex-M7), same as the Curiosity Ultra.
- **LED**: `led0` = **PB31**, active-high (`gpio-leds`).
- **UART console**: **SERCOM0**, `TX = PC0` (PAD0), `RX = PC3` (PAD3), 115200 8N1.
  - Note: SERCOM USART TXD is fixed to PAD0 in hardware, so TX must be PC0.
    (The original request of "TX on C3" is not possible; see the pinctrl file.)
- **Clock**: **external 24 MHz oscillator → DPLL0 → 240 MHz** CPU (verified
  ~241 MHz). The 24 MHz part is an *active* oscillator, so XOSC is in
  external-clock mode (`xosc-xtal-en = 0`).
  - The **SERCOM/UART is clocked from a divided DPLL** (`gclkgen1` =
    `pll0-clkout0 / 5 = 48 MHz`), not the raw 240 MHz `gclk0`. 240 MHz
    over-clocks the SERCOM (garbled output). Using the *already-running* DPLL
    (rather than a separate oscillator) also means the SERCOM clock is ready
    the instant SERCOM inits, which avoids a boot-time fault — see below.
- **Timing**: uses real **`k_msleep()`** — the kernel timer works correctly
  when the app is booted normally (see "How this board boots").

## Setup Workspace (Windows 11)

Use native Windows, not WSL: Zephyr does not currently support flashing from WSL, and the
debug probe is a USB device that WSL cannot see without extra setup.

Open **Windows Terminal** (PowerShell or Command Prompt) as a **regular user** unless a step says Administrator.

### 1. Host tools

Windows 11 ships with `winget`. Install the build dependencies:

```
winget install Kitware.CMake Ninja-build.Ninja oss-winget.gperf Python.Python.3.12 Git.Git oss-winget.dtc wget 7zip.7zip
```

Then **close the terminal and open a new one** so the new PATH is picked up.

- Use **Python 3.12**. Python 3.13 is not recommended for Zephyr on Windows (some dependencies are hard to install).
- If `7z` is not found later, add the 7-Zip folder (normally `C:\Program Files\7-Zip`) to PATH.

### 2. Avoid Windows path-length and line-ending problems

Keep the repo in a **short path** such as `C:\mega-can-fw` (not deep inside OneDrive or Downloads).
Zephyr paths get very long and Windows' default 260-character limit causes strange build errors.
In an **Administrator** terminal, turn on long paths once:

```
git config --system core.longpaths true
reg add HKLM\SYSTEM\CurrentControlSet\Control\FileSystem /v LongPathsEnabled /t REG_DWORD /d 1 /f
```

Git's default CRLF conversion on Windows can also break Zephyr's patch and scripts. Inside the
`zephyr` checkout, switch it off (do this *before* applying the patch below):

```
cd zephyr
git config core.autocrlf false
cd ..
```

### 3. venv

First make a Python virtual env (note: `uv` will not work for Zephyr):

```
py -3.12 -m venv .venv
```

Activate it. **Do this in every new terminal before using `west`.**

```
# PowerShell
.venv\Scripts\Activate.ps1

# Command Prompt (cmd.exe)
.venv\Scripts\activate.bat
```

If PowerShell says that running scripts is disabled, allow it once for your user and retry:

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Then install west and pyocd (via requirements.txt):

```
pip install -r requirements.txt
```

The serial-console step below uses `pyserial`; if `python -m serial.tools.miniterm` later says the module is missing, run `pip install pyserial`.

### 4. Zephyr

Follow the Windows tab of the [Zephyr getting started guide](https://docs.zephyrproject.org/latest/develop/getting_started/index.html) for the workspace itself.
With the venv active, the key commands (from the repo root, which is the west workspace) are:

```
west update
west packages pip --install
west zephyr-export
cd zephyr
west sdk install
cd ..
```

`west sdk install` downloads the Zephyr SDK toolchains (large). You can restrict it to the ARM
toolchain this board needs; see `west sdk install --help` for the options. Installing the Python
packages can upgrade or downgrade `west` itself; that is normal.

Once that is done, apply the diff that gets CAN working on our custom board:

```
cd zephyr
git apply ..\zephyr-can-patch.diff
cd ..
```

If `git apply` complains about whitespace or line endings, make sure you ran the
`core.autocrlf false` step above, and as a fallback use:

```
git apply --ignore-whitespace ..\zephyr-can-patch.diff
```

Now Zephyr should be setup and ready to use!

## Build & run

From the repo root, with the venv active, pick an app and give it its own build directory:

```
west build -p always -b mega_can bringup  -d bringup\build
west build -p always -b mega_can phyprobe -d phyprobe\build
west build -p always -b mega_can ethtest  -d ethtest\build
python flash.py bringup\build\zephyr\zephyr.hex
```

(On Windows `.\flash.py` does not run through the shebang line, so call it with `python`.)

Then **power-cycle the board** to run it (see "How this board boots").

Ethernet apps also load this repo's Zephyr module (`module\`) through
`ZEPHYR_EXTRA_MODULES` in their `CMakeLists.txt`; no west manifest change is
needed. See `module\README.md`.

If `west` says "command not found" (or "not recognized"), the venv is not active in this terminal, or
the venv's scripts point at an old path because the repo moved folders. Activate the venv, or use
`python -m west ...` / `.venv\Scripts\python.exe flash.py ...`, or recreate the venv.

## How this board boots — IMPORTANT

> **Update 2026-11-17 (V1 bring-up):** "programming works normally with the probe attached" is only true for a
> **blank** chip, or with a probe that drives nRESET. With the Raspberry Pi Debug Probe on a chip that already
> holds an app, SWD returns `FAULT ACK` unless the chip is parked first (`python bench\coldplug.py`), and the
> old `flash.py` silently corrupted the flash (the chip erases 4 KiB but the DFP says 128 KiB). Use the new
> `flash.py` (erase + verify) and read [FLASHING_AND_DEBUG_GUIDE.md](docs/FLASHING_AND_DEBUG_GUIDE.md).

The **factory boot ROM halts at a `BKPT` when a debug probe is attached** (a
hot-plug/debug feature: it hands control to the debugger instead of running the
app). So:

- **Programming** the image works normally with the probe attached
  (`python flash.py` / `west flash`) — pyOCD + the Microchip DFP pack.
- **Running** the app requires a **clean power-cycle with the probe NOT holding
  the core**. On a normal power-on (no debugger halting it) the boot ROM
  launches the app in thread mode and everything works — LED blinks at 1 Hz
  via `k_msleep`, UART active.
- Do **not** try to "run" the app by resuming it under the debugger: that
  inherits the boot ROM's halted/exception state, which masks interrupts
  (SysTick never fires) and makes `k_sleep` misbehave. This is a debugger
  artifact, **not** a real firmware bug — power-cycle and it runs correctly.

Workflow:

```
python flash.py       # program (probe attached)
# then power-cycle the board -> app runs
```

Then watch the heartbeats on the probe's UART. On Windows the probe's serial port shows up as a
**COM port**; find it in **Device Manager → Ports (COM & LPT)** (e.g. `COM5`), or with:

```
python -m serial.tools.miniterm --list
```

Open it at 115200 with any terminal program (PuTTY, Tera Term) or with pyserial's built-in one:

```
python -m serial.tools.miniterm COM5 115200
```

(Exit miniterm with `Ctrl+]`.) The Debug Probe normally needs no driver on Windows 11. If the COM port
or the probe does not appear, try another USB port or cable first. Only one program can hold the COM
port at a time, so close the terminal before flashing if the probe interface is shared.

To debug interactively (breakpoints etc.), use `west debug` / gdb, which loads
and runs the app under the debugger's control.

## Notes

- `k_msleep()` / `k_sleep()` work correctly on a normal boot (verified: steady
  1 Hz blink from `k_msleep(500)`). Earlier "k_sleep broken" symptoms were
  entirely the debugger-halts-boot-ROM artifact above.
- Keep peripheral clocks that are ready early: this board clocks the SERCOM
  from the already-running DPLL (`gclkgen1`) so nothing waits on a slow clock
  during init.