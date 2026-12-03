/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * mega_can Robstride 02 bench test, one motor per bus on can0..can3.
 *
 * For each bus (classic CAN 2.0B, 1 Mbit/s):
 *   1. type 0  get device ID of motor 0x7F (factory default). No answer ->
 *              report and skip the bus.
 *   2. type 18 CAN_TIMEOUT = 100 ms, then type 17 read it back. If the board
 *              stops talking, the motor drops to reset mode by itself.
 *   3. type 3  enable
 *   4. type 1  3 s of DAMPING MODE at 100 Hz: kp = 0, kd = 1, v = 0, t_ff = 0
 *              (manual 4.3.1's own demo). The motor only resists being
 *              turned by hand; it has no target to move to.
 *   5. type 4  stop
 * Feedback (type 2) is printed 5 times a second.
 *
 * SAFETY: motor shaft free (nothing attached that can be hurt), 120 ohm
 * termination at both ends of each bus, supply current-limited if possible.
 * The can0<->can5 loopback wire used by bringup/ must be removed if a motor
 * is on can0.
 *
 * NOTE on running: the factory boot ROM halts at a BKPT when a debugger is
 * attached; reset with the probe's nRESET (or power-cycle) to run.
 */

#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/can.h>
#include <zephyr/sys/printk.h>

#include <stdbool.h>
#include <math.h>
#include <string.h>

#include "robstride.h"

static uint8_t motor_id = RS_DEFAULT_MOTOR_ID; /* replaced by the ID scan if the default does not answer */
#define HOST_ID       RS_DEFAULT_HOST_ID
#define REPLY_TIMEOUT K_MSEC(20)
#define TIMEOUT_MS    100U
#define DAMP_TICKS    300 /* 3 s at 100 Hz */
/* Leg joint range recorded by hand 2026-12-02: closed 2.457, open 4.309 rad. */
#define LIM_LO        2.56f  /* soft limits: ~0.1 rad inside each end stop */
#define LIM_HI        4.21f
#define HARD_LO       2.50f  /* measured position outside these -> abort */
#define HARD_HI       4.27f
#define LEG_CENTRE    3.385f
#define RAMP_TICKS    300    /* 3 s ramp to the centre */
#define MOVE_HZ       0.4f   /* sine frequency (was 0.25) */
#define SINE_TICKS    750    /* 7.5 s = 3 cycles at 0.4 Hz */
#define FADE_TICKS    250    /* amplitude fades to 0 over the last cycle */
#define HOLD_TICKS    100    /* then 1 s standing still at the centre before STOP */
#define MOVE_AMP      0.5f   /* rad */
#define MOVE_KP       15.0f  /* was 10 */
#define MOVE_KD       1.5f   /* was 1 */
#define GET_ID_REPLY  0xFE /* bits 7..0 of a type 0 reply (manual 4.1.1) */

struct bus {
	const char *name;
	const struct device *dev;
};

/* Bench: test only this bus index (P3 = can2 -> 2). -1 = test can0..can3. */
#define ONLY_BUS 2

static const struct bus buses[] = {
	{"can0", DEVICE_DT_GET(DT_NODELABEL(can0))},
	{"can1", DEVICE_DT_GET(DT_NODELABEL(can1))},
	{"can2", DEVICE_DT_GET(DT_NODELABEL(can2))},
	{"can3", DEVICE_DT_GET(DT_NODELABEL(can3))},
};

CAN_MSGQ_DEFINE(rx_q, 16);

/* A completion callback makes can_send() return once the frame is queued; with a
 * NULL callback it blocks until the frame is ACKed on the bus, which hangs forever
 * when no node answers. */
static void tx_done(const struct device *dev, int error, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(error);
	ARG_UNUSED(user_data);
}

static int send(const struct device *dev, const struct rs_frame *rf)
{
	struct can_frame f = {
		.id = rf->id,
		.dlc = rf->len,
		.flags = CAN_FRAME_IDE, /* 29-bit ID; no FD, no BRS */
	};

	memcpy(f.data, rf->data, rf->len);
	return can_send(dev, &f, K_MSEC(10), tx_done, NULL);
}

/* Wait for the next frame of `type` (any other frames are dropped). */
static int wait_for(uint8_t type, struct rs_frame *out)
{
	struct can_frame f;
	int64_t deadline = k_uptime_get() + k_ticks_to_ms_ceil64(REPLY_TIMEOUT.ticks);

	while (k_uptime_get() < deadline) {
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

static void print_feedback(const struct rs_feedback *fb)
{
	static const char *const mode[] = {"reset", "calib", "RUN", "?"};

	printk("  id 0x%02x %-5s pos %+7.3f rad  vel %+7.3f rad/s  tq %+6.2f Nm  "
	       "temp %5.1f C  faults 0x%02x\n",
	       fb->motor_id, mode[fb->mode & 3], (double)fb->p, (double)fb->v, (double)fb->t,
	       (double)fb->temp_c, fb->faults);
	if (fb->faults) {
		printk("  faults:%s%s%s%s%s%s\n",
		       (fb->faults & RS_FAULT_UNDERVOLTAGE) ? " undervoltage" : "",
		       (fb->faults & RS_FAULT_OVERCURRENT) ? " overcurrent" : "",
		       (fb->faults & RS_FAULT_OVERTEMP) ? " over-temp" : "",
		       (fb->faults & RS_FAULT_ENCODER) ? " encoder" : "",
		       (fb->faults & RS_FAULT_OVERLOAD) ? " overload" : "",
		       (fb->faults & RS_FAULT_UNCALIBRATED) ? " uncalibrated" : "");
	}
}

/* Send a frame that the motor answers with type 2 feedback. */
static int command(const struct device *dev, const struct rs_frame *rf, struct rs_feedback *fb)
{
	struct rs_frame reply;

	if (send(dev, rf) != 0) {
		return -EIO;
	}
	if (wait_for(RS_TYPE_FEEDBACK, &reply) != 0) {
		return -ETIMEDOUT;
	}
	return rs_parse_feedback(&reply, fb);
}

static void test_bus(const struct bus *b)
{
	struct rs_frame rf, reply;
	struct rs_feedback fb;
	struct can_bus_err_cnt err;
	enum can_state state;
	const struct can_filter all_ext = {.id = 0, .mask = 0, .flags = CAN_FILTER_IDE};
	int filter;

	printk("\n=== %s ===\n", b->name);
	if (!device_is_ready(b->dev)) {
		printk("  device not ready\n");
		return;
	}
	if (can_set_mode(b->dev, CAN_MODE_NORMAL) != 0 || can_start(b->dev) != 0) {
		printk("  can_start failed\n");
		return;
	}
	filter = can_add_rx_filter_msgq(b->dev, &rx_q, &all_ext);
	can_get_state(b->dev, &state, &err);
	printk("  started: bus state %d, tx_err %u, rx_err %u\n", state, err.tx_err_cnt, err.rx_err_cnt);
	k_msgq_purge(&rx_q);

	/* 1. who's there? */
	rs_build_get_id(&rf, HOST_ID, motor_id);
	if (send(b->dev, &rf) != 0 || wait_for(RS_TYPE_GET_ID, &reply) != 0) {
		/* default ID silent: scan IDs 1..126 so an unknown ID is found (bench aid) */
		bool found = false;
		unsigned int send_fail = 0;

		printk("  default ID silent, scanning IDs 1..126\n");
		for (unsigned int id = 1; id < 0x7F && !found; id++) {
			rs_build_get_id(&rf, HOST_ID, (uint8_t)id);
			if (id % 32 == 0) {
				printk("  scan at 0x%02x (send failures so far %u)\n", id, send_fail);
			}
			if (send(b->dev, &rf) != 0) {
				send_fail++;
				continue;
			}
			if (wait_for(RS_TYPE_GET_ID, &reply) == 0) {
				motor_id = (uint8_t)id;
				printk("  ID scan: a motor answered at ID 0x%02x (using it)\n", id);
				found = true;
			}
		}
		if (found) {
			goto have_motor;
		}
		can_get_state(b->dev, &state, &err);
		printk("  no motor answered at ID 0x%02x (bus state %d, tx_err %u, rx_err %u)\n"
		       "  check: motor power, CANH/CANL, 120R at both ends, motor ID\n",
		       motor_id, state, err.tx_err_cnt, err.rx_err_cnt);
		goto out;
	}
have_motor:
	printk("  motor 0x%02x answered, unique ID %02x%02x%02x%02x%02x%02x%02x%02x\n",
	       (uint8_t)(reply.id >> 8), reply.data[0], reply.data[1], reply.data[2],
	       reply.data[3], reply.data[4], reply.data[5], reply.data[6], reply.data[7]);
	if ((reply.id & 0xFFU) != GET_ID_REPLY) {
		printk("  (unexpected low byte 0x%02x in reply ID)\n", reply.id & 0xFFU);
	}

	/* 2. motor-side watchdog, then read it back */
	rs_build_param_write_u32(&rf, HOST_ID, motor_id, RS_PARAM_CAN_TIMEOUT,
				 TIMEOUT_MS * RS_CAN_TIMEOUT_PER_MS);
	if (command(b->dev, &rf, &fb) != 0) {
		printk("  CAN_TIMEOUT write: no feedback\n");
	}
	rs_build_param_read(&rf, HOST_ID, motor_id, RS_PARAM_CAN_TIMEOUT);
	if (send(b->dev, &rf) == 0 && wait_for(RS_TYPE_PARAM_READ, &reply) == 0) {
		uint8_t id;
		uint16_t index;
		uint32_t value;

		rs_parse_param_reply(&reply, &id, &index, &value);
		printk("  CAN_TIMEOUT = %u (%u ms)%s\n", value, value / RS_CAN_TIMEOUT_PER_MS,
		       value == TIMEOUT_MS * RS_CAN_TIMEOUT_PER_MS ? "" : "  <- NOT what we wrote");
	} else {
		printk("  CAN_TIMEOUT read-back: no reply\n");
	}

	/* 3. enable */
	rs_build_enable(&rf, HOST_ID, motor_id);
	if (command(b->dev, &rf, &fb) != 0) {
		printk("  enable: no feedback\n");
		goto stop;
	}
	printk("  enabled:\n");
	print_feedback(&fb);

	/* 4. damping only: resists hand-turning, no target */
	{
		const struct rs_command damp = {.p = 0, .v = 0, .kp = 0, .kd = 1.0f, .t_ff = 0};
		int missed = 0;

		printk("  damping mode 3 s (turn the shaft by hand: it should resist)\n");
		for (int i = 0; i < DAMP_TICKS; i++) {
			rs_build_control(&rf, motor_id, &damp);
			if (command(b->dev, &rf, &fb) != 0) {
				missed++;
			} else if (i % 20 == 0) {
				print_feedback(&fb);
			}
			k_msleep(10);
		}
		printk("  %d/%d commands without feedback\n", missed, DAMP_TICKS);
	}

	/* 5. leg move inside the recorded joint range (2026-12-02: open 4.309, closed 2.457 rad).
	 * Phase A: ramp from the current position to the range centre over RAMP_TICKS.
	 * Phase B: sine of MOVE_AMP around the centre for SINE_TICKS.
	 * Every target is clamped to [LIM_LO, LIM_HI]; abort on a fault, 10 misses, or a
	 * measured position outside [HARD_LO, HARD_HI]. */
	{
		const float start = fb.p;
		int missed = 0;
		bool abort = false;

		printk("  LEG MOVE: start %+d mrad -> centre %+d mrad, then +-%d mrad sine at 0.4 Hz with fade-out + 1 s hold, "
		       "kp %d kd 1.5, limits %+d..%+d mrad\n",
		       (int)(start * 1000), (int)(LEG_CENTRE * 1000), (int)(MOVE_AMP * 1000),
		       (int)MOVE_KP, (int)(LIM_LO * 1000), (int)(LIM_HI * 1000));
		for (int i = 0; i < RAMP_TICKS + SINE_TICKS + HOLD_TICKS && !abort; i++) {
			float want;

			if (i < RAMP_TICKS) {
				want = start + (LEG_CENTRE - start) * ((float)i / RAMP_TICKS);
			} else if (i < RAMP_TICKS + SINE_TICKS) {
				int k = i - RAMP_TICKS;
				float t = k * 0.01f;
				float env = 1.0f;

				if (k < 100) {
					env = k / 100.0f;                          /* fade in over 1 s */
				} else if (k > SINE_TICKS - FADE_TICKS) {
					env = (float)(SINE_TICKS - k) / FADE_TICKS; /* fade out, last cycle */
				}
				want = LEG_CENTRE + env * MOVE_AMP * sinf(2.0f * 3.14159265f * MOVE_HZ * t);
			} else {
				want = LEG_CENTRE;                                 /* hold still */
			}
			want = (want < LIM_LO) ? LIM_LO : (want > LIM_HI) ? LIM_HI : want;

			struct rs_command mv = {.p = want, .v = 0, .kp = MOVE_KP, .kd = MOVE_KD, .t_ff = 0};

			rs_build_control(&rf, motor_id, &mv);
			if (command(b->dev, &rf, &fb) != 0) {
				if (++missed >= 10) {
					printk("  ABORT: 10 commands without feedback\n");
					abort = true;
				}
			} else if (fb.faults) {
				printk("  ABORT: motor fault\n");
				print_feedback(&fb);
				abort = true;
			} else if (i >= RAMP_TICKS && (fb.p < HARD_LO || fb.p > HARD_HI)) {
				/* checked only after the ramp: the leg may start outside (e.g. at a stop) */
				printk("  ABORT: position %+d mrad outside hard bounds\n", (int)(fb.p * 1000));
				abort = true;
			} else if (i % 25 == 0) {
				printk("  want %+6d mrad ", (int)(want * 1000));
				print_feedback(&fb);
			}
			k_msleep(10);
		}
		printk("  LEG MOVE %s, %d missed; final:\n", abort ? "ABORTED" : "done", missed);
		print_feedback(&fb);
	}

stop:
	/* 5. stop (always, even after errors) */
	rs_build_stop(&rf, HOST_ID, motor_id, false);
	if (command(b->dev, &rf, &fb) == 0) {
		printk("  stopped:\n");
		print_feedback(&fb);
	} else {
		printk("  stop: no feedback\n");
	}
out:
	if (filter >= 0) {
		can_remove_rx_filter(b->dev, filter);
	}
	/* can_stop() puts the TCAN1044 into standby (bus pins near 0 V). In bench mode
	 * (ONLY_BUS set) keep the bus running so it can be metered and scoped. */
	if (ONLY_BUS < 0) {
		can_stop(b->dev);
	}
}

/*
 * READ_POS_ONLY: never enables the motor. Sends a type-4 STOP every 200 ms (the motor stays
 * in reset mode, free to turn by hand) and prints the position from its feedback reply.
 * Used 2026-12-02 to record the leg's joint range by hand. 0 = normal test.
 */
#define READ_POS_ONLY 0

static void read_pos_loop(const struct bus *b)
{
	const struct can_filter all_ext = {.id = 0, .mask = 0, .flags = CAN_FILTER_IDE};
	struct rs_frame rf;
	struct rs_feedback fb;
	float lo = 1e9f, hi = -1e9f;

	printk("\nREAD-ONLY position monitor on %s, motor 0x%02x (motor stays DISABLED)\n",
	       b->name, motor_id);
	if (can_set_mode(b->dev, CAN_MODE_NORMAL) != 0 || can_start(b->dev) != 0) {
		printk("  can_start failed\n");
		return;
	}
	(void)can_add_rx_filter_msgq(b->dev, &rx_q, &all_ext);
	for (;;) {
		rs_build_stop(&rf, HOST_ID, motor_id, false);
		if (command(b->dev, &rf, &fb) == 0) {
			lo = (fb.p < lo) ? fb.p : lo;
			hi = (fb.p > hi) ? fb.p : hi;
			printk("  pos %+7.3f rad   (min %+7.3f  max %+7.3f)  temp %4.1f C  faults 0x%02x\n",
			       (double)fb.p, (double)lo, (double)hi, (double)fb.temp_c, fb.faults);
		} else {
			printk("  no reply (motor power off?)\n");
		}
		k_msleep(200);
	}
}

int main(void)
{
	if (READ_POS_ONLY) {
		read_pos_loop(&buses[ONLY_BUS >= 0 ? ONLY_BUS : 2]);
		return 0;
	}

	printk("\nmega_can Robstride test: motor 0x%02x, host 0x%02x, classic CAN 1 Mbit/s\n",
	       motor_id, HOST_ID);

	for (size_t i = 0; i < ARRAY_SIZE(buses); i++) {
		if (ONLY_BUS >= 0 && (int)i != ONLY_BUS) {
			continue;
		}
		test_bus(&buses[i]);
	}
	printk("\ndone. Power-cycle to run again.\n");

	if (ONLY_BUS >= 0) {
		/* Bench mode: transceiver stays awake; one get-ID frame every 100 ms so the bus
		 * can be metered (recessive ~2.5 V on CANH and CANL) and scoped. */
		const struct device *dev = buses[ONLY_BUS].dev;
		struct rs_frame rf;
		struct can_bus_err_cnt err;
		enum can_state state;

		printk("bench mode: get-ID every 100 ms on can%d, transceiver awake\n", ONLY_BUS);
		for (unsigned int n = 0;; n++) {
			rs_build_get_id(&rf, HOST_ID, motor_id);
			(void)send(dev, &rf);
			k_msleep(100);
			if (n % 20 == 0) {
				can_get_state(dev, &state, &err);
				printk("  bench: bus state %d, tx_err %u, rx_err %u\n", state,
				       err.tx_err_cnt, err.rx_err_cnt);
			}
		}
	}
	return 0;
}
