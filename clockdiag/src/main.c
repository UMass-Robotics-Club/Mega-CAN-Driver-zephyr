/*
 * clockdiag -- print the PIC32CZ CA clock/regulator status at boot and blink D6.
 *
 * All GCLK generators run from the 48 MHz DFLL (see app.overlay), so the CPU
 * and the SERCOM0 console work even if the 24 MHz XOSC / DPLL0 path fails.
 * Prints every 2 s on SERCOM0 (J4-41, 115200 8N1); led0 (PB31 = D6) toggles every 250 ms.
 */
#include <zephyr/kernel.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/sys/printk.h>

#define REG(a) (*(volatile uint32_t *)(a))

#define OSCCTRL_STATUS  0x44040010u /* b0 XOSCRDY b1 XOSCFAIL b8 DFLLRDY b24 PLL0LOCK b25 PLL1LOCK */
#define OSCCTRL_XOSCCA  0x44040014u
#define OSCCTRL_PLL0CTL 0x44040040u
#define GCLK_GENCTRL0   0x44050020u
#define MCLK_CLKDIV0    0x4405200Cu
#define SUPC_STATUS     0x4402000Cu
#define SUPC_VREGCTRL   0x4402001Cu

static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);

static void dump(void)
{
	uint32_t st = REG(OSCCTRL_STATUS);

	printk("OSCCTRL_STATUS 0x%08x  XOSCRDY=%u XOSCFAIL=%u DFLLRDY=%u PLL0LOCK=%u\n", st,
	       st & 1u, (st >> 1) & 1u, (st >> 8) & 1u, (st >> 24) & 1u);
	printk("XOSCCTRLA      0x%08x\n", REG(OSCCTRL_XOSCCA));
	printk("PLL0CTRL       0x%08x\n", REG(OSCCTRL_PLL0CTL));
	for (int i = 0; i < 3; i++) {
		uint32_t g = REG(GCLK_GENCTRL0 + 4u * i);

		printk("GENCTRL[%d]     0x%08x  SRC=%u\n", i, g, g & 0xFu);
	}
	printk("MCLK_CLKDIV0/1 0x%08x 0x%08x\n", REG(MCLK_CLKDIV0), REG(MCLK_CLKDIV0 + 4u));
	printk("SUPC_STATUS    0x%08x  SUPC_VREGCTRL 0x%08x\n", REG(SUPC_STATUS),
	       REG(SUPC_VREGCTRL));
}

int main(void)
{
	printk("\n*** mega_can clockdiag (all GCLKs on DFLL48M) ***\n");
	dump();

	if (gpio_is_ready_dt(&led)) {
		gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE);
	}

	for (int n = 0;; n++) {
		gpio_pin_toggle_dt(&led);
		k_msleep(250);
		if ((n % 8) == 7) {
			printk("--- tick %d\n", n / 8);
			dump();
		}
	}
	return 0;
}
