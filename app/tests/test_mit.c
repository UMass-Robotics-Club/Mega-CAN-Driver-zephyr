/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * Unit tests for mit.c. Expected bytes are written out by hand from the
 * ROBSTRIDE 02 manual, chapter 6, not computed with the code under test.
 */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "mit.h"
#include "robstride.h" /* RS_FAULT_*: the state fault bit order */

static int failures;

#define CHECK(cond)                                                                                \
	do {                                                                                       \
		if (!(cond)) {                                                                     \
			printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);                     \
			failures++;                                                                \
		}                                                                                  \
	} while (0)

#define CHECK_NEAR(a, b, tol) CHECK(fabsf((a) - (b)) <= (tol))

static void check_frame(const struct mit_frame *f, uint16_t id, const uint8_t data[8],
			const char *what)
{
	if (f->id != id || f->len != 8 || memcmp(f->data, data, 8) != 0) {
		printf("FAIL %s: got id 0x%03x data", what, f->id);
		for (int i = 0; i < 8; i++) {
			printf(" %02x", f->data[i]);
		}
		printf(", want id 0x%03x\n", id);
		failures++;
	}
}

/* 6.3, 6.4, 6.6, 6.7, 6.10: the fixed-pattern commands, motor 0x7F */
static void test_fixed_frames(void)
{
	struct mit_frame f;
	const uint8_t enable[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFC};
	const uint8_t stop[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFD};
	const uint8_t zero[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFE};
	const uint8_t clear[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFB};
	const uint8_t read[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0xFB};
	const uint8_t to_private[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0xFD};

	mit_build_enable(&f, 0x7F);
	check_frame(&f, 0x07F, enable, "enable (Cmd 1)");
	CHECK(f.data[6] == 0xFF); /* else it is Cmd 6, set operation mode */
	mit_build_stop(&f, 0x7F);
	check_frame(&f, 0x07F, stop, "stop (Cmd 2)");
	CHECK(f.data[6] == 0xFF); /* else it is Cmd 8, protocol switch */
	mit_build_set_zero(&f, 0x7F);
	check_frame(&f, 0x07F, zero, "set zero (Cmd 4)");
	CHECK(f.data[6] == 0xFF);
	mit_build_clear_faults(&f, 0x7F);
	check_frame(&f, 0x07F, clear, "clear faults (Cmd 5, F_CMD FF)");
	CHECK(f.data[6] == 0xFF);
	mit_build_read_faults(&f, 0x7F);
	check_frame(&f, 0x07F, read, "read faults (Cmd 5, F_CMD 00)");
	mit_build_set_protocol(&f, 0x7F, MIT_FCMD_PRIVATE);
	check_frame(&f, 0x07F, to_private, "back to private (Cmd 8, F_CMD 0)");

	/* another motor ID lands in bits 7..0 */
	mit_build_stop(&f, 0x01);
	check_frame(&f, 0x001, stop, "stop motor 1");
}

static void test_ids(void)
{
	CHECK(mit_id(MIT_MODE_CMD, 0x7F) == 0x07F);
	CHECK(mit_id(MIT_MODE_POSITION, 0x7F) == 0x17F);
	CHECK(mit_id(MIT_MODE_VELOCITY, 0x01) == 0x201);
	CHECK(mit_id(7, 0xFF) == 0x7FF); /* stays inside 11 bits */
}

/* 6.5: Cmd 3 bit packing */
static void test_control(void)
{
	struct mit_frame f;
	const struct mit_command mid = {0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
	/* angle 0x8000, vel 0x800, kp 0, kd 0, torque 0x800 */
	const uint8_t want_mid[8] = {0x80, 0x00, 0x80, 0x00, 0x00, 0x00, 0x08, 0x00};
	const struct mit_command lo = {-MIT_P_MAX, -MIT_V_MAX, 0.0f, 0.0f, -MIT_T_MAX};
	const uint8_t want_lo[8] = {0};
	/* every field at its maximum: all ones */
	const struct mit_command hi = {MIT_P_MAX, MIT_V_MAX, MIT_KP_MAX, MIT_KD_MAX, MIT_T_MAX};
	const uint8_t want_hi[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
	/* angle 0, vel FFF, kp 0, kd FFF, torque 0: checks each nibble's place */
	const struct mit_command mix = {-MIT_P_MAX, MIT_V_MAX, 0.0f, MIT_KD_MAX, -MIT_T_MAX};
	const uint8_t want_mix[8] = {0x00, 0x00, 0xFF, 0xF0, 0x00, 0xFF, 0xF0, 0x00};
	/* kp FFF, torque FFF only */
	const struct mit_command mix2 = {-MIT_P_MAX, -MIT_V_MAX, MIT_KP_MAX, 0.0f, MIT_T_MAX};
	const uint8_t want_mix2[8] = {0x00, 0x00, 0x00, 0x0F, 0xFF, 0x00, 0x0F, 0xFF};
	/* out of range and NaN clamp: vel 44 (fine for private) is 33 here */
	const struct mit_command wild = {100.0f, 44.0f, 1e6f, -3.0f, NAN};

	mit_build_control(&f, 0x7F, &mid);
	check_frame(&f, 0x07F, want_mid, "control, midpoint");
	mit_build_control(&f, 0x7F, &lo);
	check_frame(&f, 0x07F, want_lo, "control, all minimum");
	mit_build_control(&f, 0x7F, &hi);
	check_frame(&f, 0x07F, want_hi, "control, all maximum");
	mit_build_control(&f, 0x7F, &mix);
	check_frame(&f, 0x07F, want_mix, "control, vel/kd nibbles");
	mit_build_control(&f, 0x7F, &mix2);
	check_frame(&f, 0x07F, want_mix2, "control, kp/torque nibbles");
	mit_build_control(&f, 0x7F, &wild);
	{
		const uint8_t want[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x00};

		check_frame(&f, 0x07F, want, "control, clamped (p hi, v 33, kp hi, kd 0, t NaN->min)");
	}
}

static void test_scaling(void)
{
	CHECK(mit_float_to_uint(-33.0f, -33.0f, 33.0f, 12) == 0);
	CHECK(mit_float_to_uint(33.0f, -33.0f, 33.0f, 12) == 4095);
	CHECK(mit_float_to_uint(0.0f, -33.0f, 33.0f, 12) == 2048); /* 2047.5 rounds up */
	CHECK(mit_float_to_uint(NAN, -33.0f, 33.0f, 12) == 0);
	CHECK(mit_float_to_uint(1e9f, -33.0f, 33.0f, 12) == 4095);
	CHECK(mit_float_to_uint(-1e9f, -33.0f, 33.0f, 12) == 0);
	CHECK(mit_float_to_uint(MIT_P_MAX, -MIT_P_MAX, MIT_P_MAX, 16) == 65535);
	CHECK_NEAR(mit_uint_to_float(0, -17.0f, 17.0f, 12), -17.0f, 1e-6f);
	CHECK_NEAR(mit_uint_to_float(4095, -17.0f, 17.0f, 12), 17.0f, 1e-5f);
	CHECK_NEAR(mit_uint_to_float(2048, -17.0f, 17.0f, 12), 17.0f / 4095.0f, 1e-5f);
	/* round trip inside one step */
	for (float x = -30.0f; x <= 30.0f; x += 1.7f) {
		uint16_t u = mit_float_to_uint(x, -33.0f, 33.0f, 12);

		CHECK_NEAR(mit_uint_to_float(u, -33.0f, 33.0f, 12), x, 66.0f / 4095.0f);
	}
}

/* 6.1: Response 1 */
static void test_feedback(void)
{
	/* motor 0x7F, angle 0x8000, vel 0x800, torque 0xFFF, temp 0x00FA = 25.0 C */
	const struct mit_frame f = {
		.id = 0x0FD,
		.len = 8,
		.data = {0x7F, 0x80, 0x00, 0x80, 0x0F, 0xFF, 0x00, 0xFA},
	};
	const struct mit_frame shorty = {.id = 0x0FD, .len = 6};
	struct mit_feedback fb;

	CHECK(mit_parse_feedback(&f, &fb) == 0);
	CHECK(fb.motor_id == 0x7F);
	CHECK_NEAR(fb.p, 0.0f, 12.57f / 65535.0f * 1.01f);
	CHECK_NEAR(fb.v, 0.0f, 33.0f / 4095.0f * 1.01f);
	CHECK_NEAR(fb.t, 17.0f, 1e-5f);
	CHECK_NEAR(fb.temp_c, 25.0f, 1e-6f);
	CHECK(mit_parse_feedback(&shorty, &fb) == -1);
}

/* 6.7: Command 5 fault reply and its mapping onto the 6 state bits */
static void test_faults(void)
{
	/* bits 0 (overtemp), 7 (uncalibrated), 14 (overload), 16 (phase A overcurrent) */
	const struct mit_frame f = {
		.id = 0x0FD,
		.len = 8,
		.data = {0x7F, 0x81, 0x40, 0x01, 0x00, 0x00, 0x00, 0x00},
	};
	uint8_t id;
	uint32_t word;

	CHECK(mit_parse_faults(&f, &id, &word) == 0);
	CHECK(id == 0x7F);
	CHECK(word == 0x00014081UL);
	CHECK(mit_faults_to_state(word) ==
	      (RS_FAULT_OVERTEMP | RS_FAULT_UNCALIBRATED | RS_FAULT_OVERLOAD |
	       RS_FAULT_OVERCURRENT));
	CHECK(mit_faults_to_state(MIT_FAULT_UNDERVOLTAGE) == RS_FAULT_UNDERVOLTAGE);
	CHECK(mit_faults_to_state(MIT_FAULT_OVERCURRENT_B | MIT_FAULT_OVERCURRENT_C) ==
	      RS_FAULT_OVERCURRENT);
	/* no state bit for these: the gateway still reports MOTOR_FAULT */
	CHECK(mit_faults_to_state(MIT_FAULT_DRIVER_IC | MIT_FAULT_OVERVOLTAGE |
				  MIT_FAULT_HARDWARE_ID | MIT_FAULT_POS_INIT) == 0);
	CHECK(mit_faults_to_state(0) == 0);
}

int main(void)
{
	test_fixed_frames();
	test_ids();
	test_control();
	test_scaling();
	test_feedback();
	test_faults();

	if (failures) {
		printf("mit: %d check(s) FAILED\n", failures);
		return 1;
	}
	printf("mit: all tests passed\n");
	return 0;
}
