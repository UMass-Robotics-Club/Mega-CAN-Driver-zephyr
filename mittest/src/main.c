/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * mega_can MIT-protocol bench tool: one Robstride 02 on one bus (default can2 = header P3).
 *
 * The gateway (app/) never switches a motor's protocol. This tool does, and checks the
 * items docs/MCAN_V4_MIT_CHANGES.md section 8 leaves unverified. Single-key menu on the
 * console UART (115200, the reader must assert DTR):
 *
 *   p  probe: which protocol does the motor answer? (private get-ID, then MIT Stop)
 *   r  private: read CAN_TIMEOUT (0x7028)
 *   t  private: write CAN_TIMEOUT = 100 ms, save (type 22), read back
 *   m  private: switch the motor to MIT     (type 25, F_CMD 2)   asks for Y, then power-cycle MOTOR
 *   b  MIT:     switch the motor to private (Command 8, F_CMD 0) asks for Y, then power-cycle MOTOR
 *   f  MIT: read faults (Command 5)          c  MIT: clear faults
 *   d  MIT: enable, 3 s damping (kp 0, kd 1), stop
 *   h  MIT: hold current position 3 s (kp 10, kd 1) with a fault read every 20th tick
 *   l  MIT: leg move (motortest's move, +-0.3 rad, inside the recorded joint range)
 *   x  stop (both protocols)          ?  menu
 *
 * Every MIT reply is printed raw at least once: the reply's 11-bit ID (host ID), the
 * temperature and fault-word byte order are all unverified.
 *
 * If UART RX does not work, build with -DMITTEST_AUTO=<keys> (e.g. "p") to run keys at boot.
 * ('Y' confirmations must then be in the string too.)
 *
 * SAFETY: same as motortest. Leg clear, hand on the motor supply. A motor in MIT mode may
 * have no CAN_TIMEOUT: if this board stops talking mid-move the motor keeps its last
 * setpoint until stopped or powered off.
 */

#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/can.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/sys/printk.h>

#include <math.h>
#include <stdbool.h>
#include <string.h>

#include "mit.h"
#include "robstride.h"

#define BUS_NAME  "can2"
#define BUS_NODE  DT_NODELABEL(can2)
#define HOST_ID   RS_DEFAULT_HOST_ID
#define REPLY_MS  20
#define TICK_MS   10
#define TIMEOUT_MS 100U

/* Leg joint range recorded by hand 2026-12-02 (private protocol readings). */
#define LIM_LO     2.56f
#define LIM_HI     4.21f
#define HARD_LO    2.50f
#define HARD_HI    4.27f
#define LEG_CENTRE 3.385f
#define MOVE_AMP   0.3f
#define MOVE_HZ    0.4f
#define MOVE_KP    15.0f
#define MOVE_KD    1.5f
#define MAX_TEMP_C 70.0f

#ifndef MITTEST_AUTO
#define MITTEST_AUTO ""
#endif

static const struct device *const can_dev = DEVICE_DT_GET(BUS_NODE);
static const struct device *const con = DEVICE_DT_GET(DT_CHOSEN(zephyr_console));
static uint8_t motor_id = RS_DEFAULT_MOTOR_ID;

CAN_MSGQ_DEFINE(rx_q, 32);

static void tx_done(const struct device *dev, int error, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(error);
	ARG_UNUSED(user_data);
}

static void print_raw(const char *tag, const struct can_frame *f)
{
	if (f->flags & CAN_FRAME_IDE) {
		printk("    %s EXT id 0x%08x:", tag, f->id);
	} else {
		printk("    %s STD id 0x%03x:", tag, f->id);
	}
	for (int i = 0; i < f->dlc && i < 8; i++) {
		printk(" %02x", f->data[i]);
	}
	printk("\n");
}

static int send_ext(const struct rs_frame *rf)
{
	struct can_frame f = {.id = rf->id, .dlc = rf->len, .flags = CAN_FRAME_IDE};

	memcpy(f.data, rf->data, rf->len);
	return can_send(can_dev, &f, K_MSEC(10), tx_done, NULL);
}

static int send_std(const struct mit_frame *mf)
{
	struct can_frame f = {.id = mf->id, .dlc = mf->len, .flags = 0};

	memcpy(f.data, mf->data, mf->len);
	return can_send(can_dev, &f, K_MSEC(10), tx_done, NULL);
}

/* Print everything that arrives for ms milliseconds. Returns the frame count. */
static int dump_replies(int ms)
{
	struct can_frame f;
	int n = 0;
	int64_t end = k_uptime_get() + ms;

	while (k_uptime_get() < end) {
		if (k_msgq_get(&rx_q, &f, K_MSEC(1)) == 0) {
			print_raw("rx", &f);
			n++;
		}
	}
	if (n == 0) {
		printk("    (no reply in %d ms)\n", ms);
	}
	return n;
}

/* Private: send, wait for an extended frame of `type`. */
static int rs_xfer(const struct rs_frame *rf, uint8_t type, struct rs_frame *out)
{
	struct can_frame f;
	int64_t end;

	k_msgq_purge(&rx_q);
	if (send_ext(rf) != 0) {
		return -EIO;
	}
	end = k_uptime_get() + REPLY_MS;
	while (k_uptime_get() < end) {
		if (k_msgq_get(&rx_q, &f, K_MSEC(1)) != 0) {
			continue;
		}
		if (!(f.flags & CAN_FRAME_IDE) || rs_frame_type(f.id) != type) {
			continue;
		}
		out->id = f.id;
		out->len = f.dlc;
		memcpy(out->data, f.data, sizeof(out->data));
		return 0;
	}
	return -ETIMEDOUT;
}

/* MIT: send, wait for a standard frame whose byte 0 is the motor ID. verbose prints all rx. */
static int mit_xfer(const struct mit_frame *mf, struct can_frame *out, bool verbose)
{
	struct can_frame f;
	int64_t end;

	k_msgq_purge(&rx_q);
	if (send_std(mf) != 0) {
		return -EIO;
	}
	end = k_uptime_get() + REPLY_MS;
	while (k_uptime_get() < end) {
		if (k_msgq_get(&rx_q, &f, K_MSEC(1)) != 0) {
			continue;
		}
		if (verbose) {
			print_raw("rx", &f);
		}
		if (!(f.flags & CAN_FRAME_IDE) && f.dlc >= 1 && f.data[0] == motor_id) {
			*out = f;
			return 0;
		}
	}
	return -ETIMEDOUT;
}

static int mit_fb(const struct can_frame *f, struct mit_feedback *fb)
{
	struct mit_frame mf = {.id = (uint16_t)f->id, .len = f->dlc};

	memcpy(mf.data, f->data, sizeof(mf.data));
	return mit_parse_feedback(&mf, fb);
}

static void print_mit_fb(const struct mit_feedback *fb)
{
	printk("    id 0x%02x pos %+7.3f rad  vel %+7.3f rad/s  tq %+6.2f Nm  temp %5.1f C\n",
	       fb->motor_id, (double)fb->p, (double)fb->v, (double)fb->t, (double)fb->temp_c);
}

static void print_rs_fb(const struct rs_feedback *fb)
{
	static const char *const mode[] = {"reset", "calib", "RUN", "?"};

	printk("    id 0x%02x %-5s pos %+7.3f rad  vel %+7.3f rad/s  tq %+6.2f Nm  temp %5.1f C  "
	       "faults 0x%02x\n",
	       fb->motor_id, mode[fb->mode & 3], (double)fb->p, (double)fb->v, (double)fb->t,
	       (double)fb->temp_c, fb->faults);
}

/* ---- keys ---------------------------------------------------------------- */

static const char *auto_keys = MITTEST_AUTO;

static int get_key(int timeout_ms)
{
	unsigned char c;
	int64_t end = k_uptime_get() + timeout_ms;

	if (*auto_keys) {
		return *auto_keys++;
	}
	do {
		if (uart_poll_in(con, &c) == 0) {
			return c;
		}
		k_msleep(10);
	} while (timeout_ms < 0 || k_uptime_get() < end);
	return -1;
}

static bool confirm(const char *what)
{
	int k;

	printk("  %s\n  press Y (capital) within 10 s to send it, anything else cancels\n", what);
	k = get_key(10000);
	if (k == 'Y') {
		return true;
	}
	printk("  cancelled\n");
	return false;
}

/* ---- commands ------------------------------------------------------------- */

static void cmd_stop(void)
{
	struct rs_frame rf;
	struct mit_frame mf;

	rs_build_stop(&rf, HOST_ID, motor_id, false);
	(void)send_ext(&rf);
	mit_build_stop(&mf, motor_id);
	(void)send_std(&mf);
	k_msleep(5);
	k_msgq_purge(&rx_q);
}

static void cmd_probe(void)
{
	struct rs_frame rf, reply;
	struct mit_frame mf;
	struct can_frame f;
	bool priv = false, mit = false;

	printk("probe motor 0x%02x on %s\n", motor_id, BUS_NAME);
	rs_build_get_id(&rf, HOST_ID, motor_id);
	if (rs_xfer(&rf, RS_TYPE_GET_ID, &reply) == 0) {
		priv = true;
		printk("  PRIVATE: get-ID answered (reply id 0x%08x)\n", reply.id);
		rs_build_stop(&rf, HOST_ID, motor_id, false);
		if (rs_xfer(&rf, RS_TYPE_FEEDBACK, &reply) == 0) {
			struct rs_feedback fb;

			rs_parse_feedback(&reply, &fb);
			print_rs_fb(&fb);
		}
	} else {
		printk("  private: no answer\n");
	}

	mit_build_stop(&mf, motor_id);
	printk("  MIT Stop sent (STD id 0x%03x), replies:\n", mf.id);
	k_msgq_purge(&rx_q);
	if (mit_xfer(&mf, &f, true) == 0) {
		struct mit_feedback fb;

		mit = true;
		printk("  MIT: answered, reply STD id 0x%03x (= host ID the motor uses)\n", f.id);
		mit_fb(&f, &fb);
		print_mit_fb(&fb);
	} else {
		printk("  MIT: no answer with byte0 = 0x%02x\n", motor_id);
	}
	printk("  RESULT: motor speaks %s\n",
	       priv && mit ? "BOTH (?!)" : priv ? "PRIVATE" : mit ? "MIT" : "NOTHING (power? wiring?)");
}

static void cmd_read_timeout(void)
{
	struct rs_frame rf, reply;
	uint8_t id;
	uint16_t index;
	uint32_t value;

	rs_build_param_read(&rf, HOST_ID, motor_id, RS_PARAM_CAN_TIMEOUT);
	if (rs_xfer(&rf, RS_TYPE_PARAM_READ, &reply) != 0) {
		printk("  CAN_TIMEOUT read: no reply (motor not in private mode?)\n");
		return;
	}
	rs_parse_param_reply(&reply, &id, &index, &value);
	printk("  CAN_TIMEOUT (0x%04x) = %u (%u ms)\n", index, value, value / RS_CAN_TIMEOUT_PER_MS);
}

static void cmd_write_timeout(void)
{
	struct rs_frame rf, reply;

	rs_build_param_write_u32(&rf, HOST_ID, motor_id, RS_PARAM_CAN_TIMEOUT,
				 TIMEOUT_MS * RS_CAN_TIMEOUT_PER_MS);
	printk("  write CAN_TIMEOUT = %u ms: %s\n", TIMEOUT_MS,
	       rs_xfer(&rf, RS_TYPE_FEEDBACK, &reply) == 0 ? "acked" : "NO FEEDBACK");
	rs_build_save(&rf, HOST_ID, motor_id);
	printk("  save (type 22) sent, replies:\n");
	k_msgq_purge(&rx_q);
	(void)send_ext(&rf);
	(void)dump_replies(100);
	cmd_read_timeout();
	printk("  now power-cycle the MOTOR and press r: still %u ms = the save worked\n",
	       TIMEOUT_MS);
}

static void cmd_to_mit(void)
{
	struct rs_frame rf;

	if (!confirm("send private type 25, F_CMD 2 (switch motor to MIT)?")) {
		return;
	}
	cmd_stop();
	rs_build_set_protocol(&rf, HOST_ID, motor_id, MIT_FCMD_MIT);
	printk("  type 25 sent (EXT id 0x%08x), replies:\n", rf.id);
	k_msgq_purge(&rx_q);
	(void)send_ext(&rf);
	(void)dump_replies(200);
	printk("  POWER-CYCLE THE MOTOR (not the board), wait 2 s, then press p\n");
}

static void cmd_to_private(void)
{
	struct mit_frame mf;

	if (!confirm("send MIT Command 8, F_CMD 0 (switch motor to PRIVATE)?")) {
		return;
	}
	cmd_stop();
	mit_build_set_protocol(&mf, motor_id, MIT_FCMD_PRIVATE);
	printk("  Command 8 sent (STD id 0x%03x data ff ff ff ff ff ff 00 fd), replies:\n", mf.id);
	k_msgq_purge(&rx_q);
	(void)send_std(&mf);
	(void)dump_replies(200);
	printk("  POWER-CYCLE THE MOTOR (not the board), wait 2 s, then press p\n");
}

static void cmd_faults(bool clear)
{
	struct mit_frame mf;
	struct can_frame f;

	if (clear) {
		mit_build_clear_faults(&mf, motor_id);
	} else {
		mit_build_read_faults(&mf, motor_id);
	}
	printk("  MIT Command 5 %s, replies:\n", clear ? "CLEAR" : "READ");
	if (mit_xfer(&mf, &f, true) != 0) {
		printk("  no reply\n");
		return;
	}
	if (!clear) {
		struct mit_frame r = {.id = (uint16_t)f.id, .len = f.dlc};
		uint8_t id;
		uint32_t word;

		memcpy(r.data, f.data, sizeof(r.data));
		mit_parse_faults(&r, &id, &word);
		printk("  fault word (bytes 1-4 little-endian) 0x%08x -> state bits 0x%02x%s\n", word,
		       mit_faults_to_state(word), word ? "" : "  (no faults)");
		printk("  (big-endian reading would be 0x%02x%02x%02x%02x)\n", f.data[1], f.data[2],
		       f.data[3], f.data[4]);
	}
}

/* Enable; returns the first feedback position, or NAN. */
static float mit_enable(void)
{
	struct mit_frame mf;
	struct can_frame f;
	struct mit_feedback fb;

	mit_build_enable(&mf, motor_id);
	printk("  enable, replies:\n");
	if (mit_xfer(&mf, &f, true) != 0) {
		printk("  enable: no reply\n");
		return NAN;
	}
	mit_fb(&f, &fb);
	print_mit_fb(&fb);
	return fb.p;
}

/*
 * Control loop at 100 Hz for `ticks`. mode 0 = damping, 1 = hold `target` with fault read
 * every 20th tick, 2 = leg move from `target` (start). Always ends with a stop.
 */
static void mit_loop(int kind, int ticks, float target)
{
	const float start = target;
	struct mit_frame mf;
	struct can_frame f;
	struct mit_feedback fb = {0};
	int missed = 0, fault_ticks = 0;
	float max_dev = 0.0f, max_dev_after_fr = 0.0f;
	bool abort = false, last_was_fr = false;

	for (int i = 0; i < ticks && !abort; i++) {
		struct mit_command c = {0};
		float want = target;

		if (kind == 0) {
			c.kd = 1.0f;
		} else if (kind == 1) {
			c.p = target;
			c.kp = 10.0f;
			c.kd = 1.0f;
		} else {
			const int ramp = 300, sine = 750, fade = 250;

			if (i < ramp) {
				want = start + (LEG_CENTRE - start) * ((float)i / ramp);
			} else if (i < ramp + sine) {
				int k = i - ramp;
				float env = k < 100 ? k / 100.0f
					  : k > sine - fade ? (float)(sine - k) / fade : 1.0f;

				want = LEG_CENTRE +
				       env * MOVE_AMP * sinf(2.0f * 3.14159265f * MOVE_HZ * k * 0.01f);
			} else {
				want = LEG_CENTRE;
			}
			want = want < LIM_LO ? LIM_LO : want > LIM_HI ? LIM_HI : want;
			c.p = want;
			c.kp = MOVE_KP;
			c.kd = MOVE_KD;
		}

		bool fr = kind == 1 && i > 0 && i % 20 == 0;

		if (fr) {
			mit_build_read_faults(&mf, motor_id);
			fault_ticks++;
		} else {
			mit_build_control(&mf, motor_id, &c);
		}
		if (mit_xfer(&mf, &f, i == 0) != 0) {
			if (++missed >= 10) {
				printk("  ABORT: 10 commands without a reply\n");
				abort = true;
			}
		} else if (!fr) {
			mit_fb(&f, &fb);
			if (fb.temp_c > MAX_TEMP_C) {
				printk("  ABORT: temperature %d C\n", (int)fb.temp_c);
				abort = true;
			}
			if (kind == 1) {
				float d = fabsf(fb.p - target);

				max_dev = d > max_dev ? d : max_dev;
				if (last_was_fr) {
					max_dev_after_fr = d > max_dev_after_fr ? d : max_dev_after_fr;
				}
			}
			if (kind == 2 && i >= 300 && (fb.p < HARD_LO || fb.p > HARD_HI)) {
				printk("  ABORT: position %+d mrad outside hard bounds\n",
				       (int)(fb.p * 1000));
				abort = true;
			}
			if (i % 25 == 0) {
				if (kind == 2) {
					printk("  want %+6d mrad", (int)(want * 1000));
				}
				print_mit_fb(&fb);
			}
		} else if (i == 20) {
			print_raw("fault-read reply", &f);
		}
		last_was_fr = fr;
		k_msleep(TICK_MS);
	}
	cmd_stop();
	printk("  %s, %d/%d ticks without reply; final:\n", abort ? "ABORTED" : "done", missed, ticks);
	print_mit_fb(&fb);
	if (kind == 1) {
		printk("  hold: max deviation %d mrad overall, %d mrad on the tick after a fault read "
		       "(%d fault reads)\n",
		       (int)(max_dev * 1000), (int)(max_dev_after_fr * 1000), fault_ticks);
	}
}

static void cmd_damp(void)
{
	if (isnan(mit_enable())) {
		cmd_stop();
		return;
	}
	printk("  damping 3 s (kp 0, kd 1): turn the shaft by hand, it should resist\n");
	mit_loop(0, 300, 0.0f);
}

static void cmd_hold(void)
{
	float p = mit_enable();

	if (isnan(p)) {
		cmd_stop();
		return;
	}
	printk("  hold %+d mrad 3 s (kp 10, kd 1), fault read every 20th tick\n", (int)(p * 1000));
	mit_loop(1, 300, p);
}

static void cmd_leg(void)
{
	float p;

	if (!confirm("LEG MOVE in MIT: ramp to centre, +-0.3 rad sine at 0.4 Hz, kp 15. Leg clear?")) {
		return;
	}
	p = mit_enable();
	if (isnan(p)) {
		cmd_stop();
		return;
	}
	if (p < HARD_LO - 0.3f || p > HARD_HI + 0.3f) {
		printk("  REFUSED: position %+d mrad is far outside the recorded range: MIT zero may "
		       "differ from private. Not moving.\n", (int)(p * 1000));
		cmd_stop();
		return;
	}
	mit_loop(2, 300 + 750 + 100, p);
}

static void menu(void)
{
	printk("\nkeys: p probe | r read CAN_TIMEOUT | t write+save CAN_TIMEOUT | m ->MIT | b ->private\n"
	       "      f read faults | c clear faults | d damping | h hold+fault-read | l leg move | "
	       "x stop | ? menu\n");
}

int main(void)
{
	const struct can_filter all_ext = {.id = 0, .mask = 0, .flags = CAN_FILTER_IDE};
	const struct can_filter all_std = {.id = 0, .mask = 0, .flags = 0};

	printk("\nmega_can MIT bench tool: motor 0x%02x on %s, host 0x%02x, 1 Mbit/s\n", motor_id,
	       BUS_NAME, HOST_ID);
	if (!device_is_ready(can_dev) || can_set_mode(can_dev, CAN_MODE_NORMAL) != 0 ||
	    can_start(can_dev) != 0) {
		printk("CAN start failed\n");
		return 0;
	}
	if (can_add_rx_filter_msgq(can_dev, &rx_q, &all_ext) < 0 ||
	    can_add_rx_filter_msgq(can_dev, &rx_q, &all_std) < 0) {
		printk("RX filter failed\n");
	}
	if (*auto_keys) {
		printk("auto keys: \"%s\"\n", auto_keys);
	}
	cmd_probe();
	menu();

	for (;;) {
		int k = get_key(-1);

		if (k == '\r' || k == '\n' || k == ' ') {
			continue;
		}
		printk("\n> %c\n", k);
		switch (k) {
		case 'p': cmd_probe(); break;
		case 'r': cmd_read_timeout(); break;
		case 't': cmd_write_timeout(); break;
		case 'm': cmd_to_mit(); break;
		case 'b': cmd_to_private(); break;
		case 'f': cmd_faults(false); break;
		case 'c': cmd_faults(true); break;
		case 'd': cmd_damp(); break;
		case 'h': cmd_hold(); break;
		case 'l': cmd_leg(); break;
		case 'x': cmd_stop(); printk("  stop sent (private + MIT)\n"); break;
		default: menu(); break;
		}
		printk("ready\n");
	}
	return 0;
}
