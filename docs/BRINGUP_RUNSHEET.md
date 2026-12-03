# MEGA-CAN (GIGE) Bring-up Run Sheet: Flash + Ethernet

Goal: flash `phyprobe` over SWD, confirm the KSZ9031 PHY links to the laptop at **1 Gbps**, then ping with `ethtest`.
Do the steps **in order** and stop at the first one that fails. Full background: `ON_BOARD_TESTING.md` (§0.0, §3.2, §3.3).

> For Claude Code: the user is on **Windows (PowerShell)**. The Zephyr workspace is `C:\zephyr` (SDK installed, `pic32cz_ca80_cult` built before). The app repo is `C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr`; its own `zephyr/` folder is empty, so build from `C:\zephyr`. The board is powered from a bench supply into **P8** (5.0 V), not J3. **Never plug USB-C into the board** (USB is miswired; R30 backfeeds VBUS).

---

## 0. Software setup (skip anything already done)

```powershell
# 0.1 Team Zephyr patch, on its own branch
cd C:\zephyr\zephyr
git status                       # must be clean
git checkout -b mega-can
git apply --check C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\zephyr-can-patch.diff
git apply         C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\zephyr-can-patch.diff

# 0.2 pyOCD (same Python that runs west)
pip install pyocd==0.45.1 libusb-package

# 0.3 Build phyprobe (compile-only, no board needed)
cd C:\zephyr
west build -p always -b mega_can C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\phyprobe -d C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\phyprobe\build
```
- [ ] `git apply --check` is clean. If not, stop: the Zephyr version doesn't match the patch.
- [ ] The build ends with a memory usage table.

Other tools: **PuTTY** (serial terminal). For the logic analyzer: **PulseView** + **Zadig** (WinUSB driver).

---

## 1. Connections (board UNPOWERED)

| Probe "D" (SWD) cable | J2 pin | Signal |
|---|---|---|
| SD | **2** | SWDIO |
| SC | **4** | SWCLK |
| GND | **19** | GND |

- Probe → laptop USB.
- Cat6: board **J9** → USB-C hub Ethernet port.

Meter checks (black probe on **P8 pin 2** = GND):
- [ ] J2 pin 19 **beeps** to GND.
- [ ] J2 pins 2 and 4 **don't** beep to GND or to each other.

---

## 2. Power (bench supply → P8)

1. Set **5.00 V**, current limit **0.20 A**, **output OFF**.
2. Grabbers: **+ → P8 pin 1**, **− → P8 pin 2**.
3. Output **ON**.

| Check | Expect | STOP if |
|---|---|---|
| Supply current | tens of mA, steady | climbing, or hits 0.20 A |
| P7 pin 1 (3.3 V rail) | **~3.42 V** (R1 = 470k) | > 3.6 V |
| TP7 (MCU 1.8 V) | 1.75–1.85 V | way off |
| TP6 (ETH 3.3 V) | same as P7 | differs |
| TP8 (PHY 1.2 V) | ~1.2 V (0 V is OK before firmware) | n/a |
| LEDs D5 / D3 / D1 | on | any off |

---

## 3. Talk to the MCU (SWD sanity check)

```powershell
cd C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr
pyocd list
pyocd commander -t pic32cz8110ca80208 --pack Microchip.PIC32CZ-CA80_DFP.1.7.219.pack
#   at the prompt:  exit
```
- [ ] `pyocd list` shows the probe (CMSIS-DAP / Debug Probe).
- [ ] `commander` connects and gives a prompt.

If it fails: check the SWD wiring and that 2/4 aren't swapped. Read the U9 marking: `flash.py` assumes **PIC32CZ8110CA80208** + the CA80 DFP. A CA90/CA91 or 4010 part needs a different target/pack.

---

## 4. Flash phyprobe

```powershell
python flash.py phyprobe\build\zephyr\zephyr.hex
```
Then **power-cycle** the board (supply output OFF → 2 s → ON). The boot ROM halts if a debugger is actively attached, so "run" means power-cycle. If nothing runs, disconnect the SWD wires and power-cycle again.

- [ ] Flash completes without errors.

---

## 5. Ethernet link check (the main goal)

```powershell
Get-NetAdapter | Format-Table Name, InterfaceDescription, Status, LinkSpeed
```

| Hub Ethernet shows | Meaning | Next |
|---|---|---|
| **Up, 1 Gbps** | PHY + 25 MHz clock + straps + magnetics + RJ45 OK | Step 7 |
| Up, 100 Mbps | PHY alive; gigabit negotiation issue | Try another Cat6, check the hub is gigabit, then step 6 |
| Disconnected | PHY not linking | Step 6 (UART), check TP8 1.2 V and U5 |

---

## 6. UART output (for diagnosis)

Probe "U" (UART) cable → J4 (1.27 mm, use grabbers):

| Probe | J4 pin | Signal |
|---|---|---|
| RX | **41** | board TX (PC0) |
| TX | **47** | board RX (PC3) |
| GND | **39** | GND |

PuTTY: Serial, probe's COM port (Device Manager → Ports), **115200 8N1**. Power-cycle the board.

What `phyprobe` prints:

| Output | Meaning | If wrong |
|---|---|---|
| `PHY straps while in reset: ...` with no WARNING | strap lines OK | WARNING → RXD0-3 / RX_DV / RX_CLK lines loaded or shorted |
| `PASS: KSZ9031 answers at MDIO address 3` | PHY alive | |
| `PASS` at another address | PHY alive; LED straps float, which is expected on this board | Set `reg = <N>` on `ethernet-phy@3` in `boards/microchip/mega_can/mega_can-gmac.dtsi`, rebuild |
| all `0xFFFF` | nobody answered | TP6 3.3 V, **TP8 1.2 V (Q3)**, **25 MHz at U5 / PHY XI pin 61** (crystal substitution?), RESET_N (U23 pin 56), MDIO pull-up R58 |
| all `0x0000` | MDIO stuck low | short on MDIO / R58 |
| `link UP: 1000BASE-T full duplex` | gigabit link | Step 7 |

If PuTTY is silent: put a logic analyzer channel on **J4-41** + GND, PulseView UART decoder at 115200.

---

## 7. ethtest: ping + gigabit stress

**Laptop:** Settings → Network → (hub) Ethernet → IP assignment **Manual**: IPv4 **192.168.10.1**, mask **255.255.255.0**, no gateway.

```powershell
cd C:\zephyr
west build -p always -b mega_can C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\ethtest -d C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\ethtest\build
cd C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr
python flash.py ethtest\build\zephyr\zephyr.hex
# power-cycle the board, then:
ping -n 20 192.168.10.2
ping -n 1000 -l 1472 192.168.10.2      # full-size frames = real gigabit stress
```
On the board's UART shell: `net iface` (link 1000, IP 192.168.10.2), `net stats` (**CRC / alignment errors must be 0**).

- [ ] 20/20 replies.
- [ ] 1000/1000 with 1472-byte frames, 0 % loss.
- [ ] `net stats` 0 CRC errors.

If 1000 Mbit misbehaves: in the hub adapter's Properties → Speed & Duplex, force **100 Mbps Full**.
- 100 works, 1000 doesn't → gigabit clock path (GTX_CLK on PD5 / R26, RX_CLK / R52, U4 select). First cheap fix: R26/R52 0 Ω → 22-33 Ω.
- 100 also fails → driver or TX_CLK mux (PA22 / U4 / R67).

---

## Results (fill in)

| Step | Result | Notes |
|---|---|---|
| 2: supply current / P7 / TP7 / TP8 | | |
| 3: pyocd connect | | |
| 4: flash | | |
| 5: link status / speed | | |
| 6: PHY address / straps | | |
| 7: ping loss / CRC errors | | |
