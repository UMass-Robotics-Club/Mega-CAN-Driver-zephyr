/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * mega_can KSZ9031 PHY strap SWEEP. Companion to ../phyprobe (the reference, left untouched).
 *
 * WHY THIS EXISTS (BRINGUP_SESSION_NOTES.md section 10, 2026-11-18)
 *   phyprobe resets the PHY with one fixed set of straps and scans MDIO: every read is 0xFFFF.
 *   Power (TP6 3.4 V, TP8 1.2 V) and RESET_N (3.4 V) are fine. The KSZ9031 latches its straps at
 *   reset release (datasheet DS00002096E p12): MODE[3:0] = 0001 is GMII/MII; 0100 is NAND-tree test
 *   mode and 0111 is chip power-down (MDIO off); everything else is "reserved". The board has no
 *   strap resistors, so this app tries MANY strap combinations and scans MDIO after each one.
 *
 * WHAT IT DOES
 *   Phase 1  19 trials, each = full PHY reset with a different strap set:
 *              4 x (MODE=0001, every CLK125_EN / PHYAD2 combination), then MODE = 0000..1111
 *              (except 0001) with CLK125_EN=0, PHYAD2=0. After each reset it scans MDIO
 *              (trial 1 scans all 32 addresses, the rest 0-7, the datasheet's address range).
 *              The strap pins are read back before every release; a mismatch is flagged.
 *   Phase 2  TP1 test: MODE=0001, CLK125_EN=1 (PHY outputs 125 MHz on CLK125_NDO, pin 55 = TP1).
 *              Holds that state for 45 s while you measure TP1 with a multimeter (DC):
 *                about 1.6 V  -> the PHY is clocked and running (so the MDIO path is the suspect)
 *                0 V or 3.3 V -> the PHY is not running (25 MHz clock U5, strap latch, or the PHY)
 *   Phase 3  if any trial got a KSZ9031 answer: reprints which strap set worked, then behaves like
 *              phyprobe (register dump, link watch). If none did: says so and blinks slowly.
 *
 * Results go to the SERCOM0 UART at 115200 (reader MUST assert DTR, see FLASHING_AND_DEBUG_GUIDE.md).
 * LED: toggles once per trial (phase 1), fast during the TP1 hold, 1 Hz in the final loop.
 *
 * SAFETY: straps are driven only with the MCU's weak internal pulls (as phyprobe does), never as
 * push-pull outputs, so the MCU never fights the PHY's RXD outputs after reset release.
 *
 * STATUS (2026-11-18): written, NOT YET RUN on hardware when committed. Update this block with the result.
 *
 * Register numbers: IEEE 802.3 clause 22 and KSZ9031MNX datasheet DS00002096E.
 */

#include <zephyr/kernel.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/mdio.h>
#include <zephyr/sys/printk.h>

#define REG_BMCR       0x00
#define REG_BMSR       0x01
#define REG_PHYID1     0x02
#define REG_PHYID2     0x03
#define REG_ANAR       0x04
#define REG_ANLPAR     0x05
#define REG_GBCR       0x09
#define REG_GBSR       0x0A
#define REG_KSZ_PHYCTL 0x1F

#define BMSR_LINK      BIT(2)
#define BMSR_AN_DONE   BIT(5)
#define GBSR_LP_1000FD BIT(11)
#define KSZ_SPD_1000   BIT(6)
#define KSZ_SPD_100    BIT(5)
#define KSZ_SPD_10     BIT(4)
#define KSZ_FULL_DPLX  BIT(3)
#define KSZ_MASTER     BIT(2)

#define KSZ_PHYID1     0x0022
#define KSZ_PHYID2     0x1620 /* low 4 bits = silicon revision */
#define NO_PHY         0xFF

/* Strap order (matches app.overlay eth-strap-gpios): MODE0, MODE1, MODE2, MODE3, CLK125_EN, PHYAD2 */
enum { S_MODE0, S_MODE1, S_MODE2, S_MODE3, S_CLK125, S_PHYAD2, S_COUNT };

static const struct device *const mdio = DEVICE_DT_GET(DT_NODELABEL(mdio_bb));
static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
static const struct gpio_dt_spec phy_reset =
	GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), eth_reset_gpios);
static const struct gpio_dt_spec txclk_sel =
	GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), eth_txclk_sel_gpios);
static const struct gpio_dt_spec phy_int =
	GPIO_DT_SPEC_GET(DT_PATH(zephyr_user), eth_int_gpios);

#define STRAP_NODE DT_PATH(zephyr_user)
#define STRAP_SPEC(node, prop, idx) GPIO_DT_SPEC_GET_BY_IDX(node, prop, idx),
static const struct gpio_dt_spec straps[] = {
	DT_FOREACH_PROP_ELEM(STRAP_NODE, eth_strap_gpios, STRAP_SPEC)
};
static const char *const strap_name[] = { "MODE0", "MODE1", "MODE2", "MODE3", "CLK125_EN", "PHYAD2" };
BUILD_ASSERT(ARRAY_SIZE(straps) == S_COUNT);

struct trial {
	uint8_t mode;   /* MODE[3:0] */
	uint8_t clk125; /* CLK125_EN */
	uint8_t phyad2; /* PHYAD2 */
};

/* Phase 1 trial list: the 4 sensible MODE=0001 variants first, then every other MODE value. */
#define MAX_TRIALS 32
static struct trial trials[MAX_TRIALS];
static int n_trials;

struct hit {
	bool found;
	struct trial t;
	uint8_t addr;
	uint16_t id2;
};
static struct hit first_hit;
static int hit_count;

static uint16_t rd(uint8_t addr, uint8_t reg)
{
	uint16_t v = 0xFFFF;

	if (mdio_read(mdio, addr, reg, &v) != 0) {
		return 0xFFFF; /* a failed access is reported as "nobody answered" */
	}
	return v;
}

static int pins_init(void)
{
	if (!gpio_is_ready_dt(&led) || !gpio_is_ready_dt(&phy_reset) ||
	    !gpio_is_ready_dt(&txclk_sel) || !gpio_is_ready_dt(&phy_int) || !device_is_ready(mdio)) {
		printk("GPIO or MDIO device not ready\n");
		return -ENODEV;
	}
	for (size_t i = 0; i < S_COUNT; i++) {
		if (!gpio_is_ready_dt(&straps[i])) {
			printk("strap GPIO %s not ready\n", strap_name[i]);
			return -ENODEV;
		}
	}
	gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE);
	/* TX clock switch open: PHY TX_CLK stays off PD5 (safe state, as in phyprobe). */
	gpio_pin_configure_dt(&txclk_sel, GPIO_OUTPUT_INACTIVE);
	gpio_pin_configure_dt(&phy_int, GPIO_INPUT);
	gpio_pin_configure_dt(&phy_reset, GPIO_OUTPUT_ACTIVE); /* active = RESET_N low */
	return 0;
}

/*
 * One full PHY reset with the given straps. Timing follows DS00002096E Table 7-7:
 * reset held 20 ms (>= 10 ms), straps stable well before and 1 ms after the release edge,
 * then >= 100 ms before the first MDIO access (the datasheet minimum is 100 us).
 * Returns how many strap pins did not read back at the requested level.
 */
static int phy_reset_with(const struct trial *t, bool quiet)
{
	uint8_t lvl[S_COUNT] = {
		[S_MODE0] = (t->mode >> 0) & 1, [S_MODE1] = (t->mode >> 1) & 1,
		[S_MODE2] = (t->mode >> 2) & 1, [S_MODE3] = (t->mode >> 3) & 1,
		[S_CLK125] = t->clk125,         [S_PHYAD2] = t->phyad2,
	};
	int bad = 0;

	gpio_pin_set_dt(&phy_reset, 1);
	for (size_t i = 0; i < S_COUNT; i++) {
		gpio_pin_configure_dt(&straps[i], GPIO_INPUT | (lvl[i] ? GPIO_PULL_UP : GPIO_PULL_DOWN));
	}
	k_msleep(20);
	for (size_t i = 0; i < S_COUNT; i++) {
		int v = gpio_pin_get_dt(&straps[i]);

		if (v != lvl[i]) {
			bad++;
			if (!quiet) {
				printk("    WARNING: %s reads %d, wanted %u\n", strap_name[i], v, lvl[i]);
			}
		}
	}
	gpio_pin_set_dt(&phy_reset, 0); /* straps latch on this edge */
	k_msleep(1);
	for (size_t i = 0; i < S_COUNT; i++) {
		gpio_pin_configure_dt(&straps[i], GPIO_INPUT); /* pulls off; PHY owns the pins now */
	}
	k_msleep(100);
	return bad;
}

/* Scan MDIO addresses [lo, hi]. Returns the first KSZ9031 address or NO_PHY. *saw_other = any other ID. */
static uint8_t scan(uint8_t lo, uint8_t hi, uint16_t *id2_out, bool *saw_other)
{
	uint8_t found = NO_PHY;

	*saw_other = false;
	for (uint8_t a = lo; a <= hi; a++) {
		uint16_t id1 = rd(a, REG_PHYID1);
		uint16_t id2 = rd(a, REG_PHYID2);

		if ((id1 == 0xFFFF && id2 == 0xFFFF) || (id1 == 0x0000 && id2 == 0x0000)) {
			continue;
		}
		if (id1 == KSZ_PHYID1 && (id2 & 0xFFF0) == KSZ_PHYID2) {
			if (found == NO_PHY) {
				found = a;
				*id2_out = id2;
			}
		} else {
			*saw_other = true;
			printk("    addr %2u answered with PHYID1=0x%04x PHYID2=0x%04x (not a KSZ9031)\n",
			       a, id1, id2);
		}
	}
	return found;
}

static void build_trials(void)
{
	/* the four MODE=0001 variants (the valid GMII/MII setting) */
	for (int c = 0; c < 2; c++) {
		for (int p = 0; p < 2; p++) {
			trials[n_trials++] = (struct trial){ .mode = 1, .clk125 = c, .phyad2 = p };
		}
	}
	/* every other MODE value, to see if any wrong latch is what keeps the PHY silent */
	for (int m = 0; m < 16; m++) {
		if (m != 1) {
			trials[n_trials++] = (struct trial){ .mode = m, .clk125 = 0, .phyad2 = 0 };
		}
	}
}

static const char *mode_note(uint8_t m)
{
	switch (m) {
	case 1:
		return "GMII/MII (the valid setting)";
	case 4:
		return "NAND-tree test mode";
	case 7:
		return "chip power-down (MDIO off)";
	default:
		return "reserved";
	}
}

static void dump(uint8_t a)
{
	uint16_t bmsr = rd(a, REG_BMSR);

	bmsr = rd(a, REG_BMSR);
	printk("\nPHY registers (addr %u):\n", a);
	printk("  BMCR   0x%04x  basic control\n", rd(a, REG_BMCR));
	printk("  BMSR   0x%04x  link %s, autoneg %s\n", bmsr, (bmsr & BMSR_LINK) ? "UP" : "down",
	       (bmsr & BMSR_AN_DONE) ? "done" : "not done");
	printk("  ANAR   0x%04x  we advertise (10/100)\n", rd(a, REG_ANAR));
	printk("  GBCR   0x%04x  we advertise (1000)\n", rd(a, REG_GBCR));
	printk("  1Fh    0x%04x  KSZ PHY control\n", rd(a, REG_KSZ_PHYCTL));
	printk("  INT_N  %s\n", gpio_pin_get_dt(&phy_int) ? "asserted" : "idle");
}

static void report_link(uint8_t a)
{
	uint16_t bmsr;
	uint16_t ctl;

	(void)rd(a, REG_BMSR);
	bmsr = rd(a, REG_BMSR);
	if (!(bmsr & BMSR_LINK)) {
		printk("link DOWN\n");
		return;
	}
	ctl = rd(a, REG_KSZ_PHYCTL);
	const char *dplx = (ctl & KSZ_FULL_DPLX) ? "full" : "half";

	if (ctl & KSZ_SPD_1000) {
		uint16_t gbsr = rd(a, REG_GBSR);

		printk("link UP: 1000BASE-T %s duplex, %s (partner 1000FD=%d)\n", dplx,
		       (ctl & KSZ_MASTER) ? "master" : "slave", !!(gbsr & GBSR_LP_1000FD));
	} else if (ctl & (KSZ_SPD_100 | KSZ_SPD_10)) {
		printk("link UP: %s %s duplex (partner ANLPAR=0x%04x)\n",
		       (ctl & KSZ_SPD_100) ? "100BASE-TX" : "10BASE-T", dplx, rd(a, REG_ANLPAR));
	} else {
		printk("link UP but no speed bit set yet (1Fh=0x%04x)\n", ctl);
	}
}

static void phase1(void)
{
	printk("\n=== PHASE 1: %d strap trials (reset + MDIO scan each) ===\n", n_trials);
	for (int i = 0; i < n_trials; i++) {
		const struct trial *t = &trials[i];
		uint16_t id2 = 0;
		bool other;
		int bad = phy_reset_with(t, false);
		uint8_t a = (i == 0) ? scan(0, 31, &id2, &other) : scan(0, 7, &id2, &other);

		printk("T%02d MODE=%u%u%u%u (%s) CLK125_EN=%u PHYAD2=%u%s -> ", i + 1, (t->mode >> 3) & 1,
		       (t->mode >> 2) & 1, (t->mode >> 1) & 1, t->mode & 1, mode_note(t->mode), t->clk125,
		       t->phyad2, bad ? " [STRAP READBACK MISMATCH]" : "");
		if (a != NO_PHY) {
			printk("KSZ9031 ANSWERS at address %u (PHYID2=0x%04x)\n", a, id2);
			hit_count++;
			if (!first_hit.found) {
				first_hit = (struct hit){ .found = true, .t = *t, .addr = a, .id2 = id2 };
			}
		} else {
			printk("%s\n", other ? "something else answered (see above)" : "no answer (all 0xFFFF/0x0000)");
		}
		gpio_pin_toggle_dt(&led);
	}
	printk("\nPhase 1 result: %d of %d trials got a KSZ9031 answer.\n", hit_count, n_trials);
}

static void phase2_tp1(void)
{
	const struct trial t = { .mode = 1, .clk125 = 1, .phyad2 = 0 };
	uint16_t id2 = 0;
	bool other;

	printk("\n=== PHASE 2: TP1 125 MHz test (MODE=0001, CLK125_EN=1) ===\n");
	(void)phy_reset_with(&t, false);
	printk("MEASURE NOW: multimeter DC volts, black on GND, red on TP1 (PHY pin 55, CLK125_NDO).\n");
	printk("  about 1.6 V (average of a 125 MHz square wave) = PHY is clocked and running\n");
	printk("  0 V or 3.3 V steady                              = PHY not running / clock disabled\n");
	printk("Holding this state for 45 s...\n");
	for (int s = 45; s > 0; s--) {
		for (int k = 0; k < 4; k++) {
			gpio_pin_toggle_dt(&led);
			k_msleep(250);
		}
		if (s % 5 == 0) {
			uint8_t a = scan(0, 7, &id2, &other);

			printk("  %2d s left, MDIO scan 0-7: %s\n", s,
			       a != NO_PHY ? "KSZ9031 ANSWERED" : "no answer");
			if (a != NO_PHY && !first_hit.found) {
				first_hit = (struct hit){ .found = true, .t = t, .addr = a, .id2 = id2 };
				hit_count++;
			}
		}
	}
}

int main(void)
{
	bool last_link = false;
	bool first = true;

	printk("\nmega_can KSZ9031 PHY strap SWEEP (reference app: phyprobe)\n");
	if (pins_init() != 0) {
		return 0;
	}
	build_trials();
	k_msleep(200); /* supplies stable well over 10 ms before the first reset release */

	phase1();
	phase2_tp1();

	if (first_hit.found) {
		printk("\n=== RESULT: the PHY ANSWERED. First working strap set: MODE=%u CLK125_EN=%u PHYAD2=%u, "
		       "address %u ===\n", first_hit.t.mode, first_hit.t.clk125, first_hit.t.phyad2,
		       first_hit.addr);
		printk("Re-running that reset and watching the link (plug/unplug the cable):\n");
		(void)phy_reset_with(&first_hit.t, true);
		dump(first_hit.addr);
		while (1) {
			uint16_t bmsr;
			bool link;

			(void)rd(first_hit.addr, REG_BMSR);
			bmsr = rd(first_hit.addr, REG_BMSR);
			link = (bmsr & BMSR_LINK) != 0;
			if (first || link != last_link) {
				report_link(first_hit.addr);
				last_link = link;
				first = false;
			}
			gpio_pin_toggle_dt(&led);
			k_msleep(1000);
		}
	}

	printk("\n=== RESULT: NO strap combination made the PHY answer on MDIO ===\n");
	printk("Straps are not the problem (the pins read back correctly every trial unless flagged).\n");
	printk("Remaining suspects: the 25 MHz clock from U5 (PHY XI pin 61), the PHY itself, or the\n");
	printk("MDC/MDIO path (PA3/PA4 -> pins 50/51). Use the TP1 result above to split them:\n");
	printk("  TP1 about 1.6 V -> PHY runs: look at the MDC/MDIO wiring and MDIO timing.\n");
	printk("  TP1 steady      -> PHY not running: measure U5 OUT with a scope or swap U5.\n");
	while (1) {
		gpio_pin_toggle_dt(&led);
		k_msleep(1000);
	}
	return 0;
}
