/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * Robstride 02 MIT-protocol frames. See mit.h for the frame layout.
 */

#include "mit.h"

#include <string.h>

/* State fault bits: same values as RS_FAULT_* / FAULT_* in protocol.py */
#define ST_UNDERVOLTAGE (1U << 0)
#define ST_OVERCURRENT  (1U << 1)
#define ST_OVERTEMP     (1U << 2)
#define ST_ENCODER      (1U << 3) /* nothing in the MIT word maps here */
#define ST_OVERLOAD     (1U << 4)
#define ST_UNCALIBRATED (1U << 5)

uint16_t mit_id(uint8_t mode, uint8_t motor_id)
{
	return (uint16_t)(((mode & 0x7U) << 8) | motor_id);
}

uint16_t mit_float_to_uint(float x, float min, float max, unsigned int bits)
{
	const float full = (float)((1UL << bits) - 1UL);

	if (!(x > min)) { /* also catches NaN */
		return 0;
	}
	if (x >= max) {
		return (uint16_t)full;
	}
	return (uint16_t)((x - min) * full / (max - min) + 0.5f);
}

float mit_uint_to_float(uint16_t u, float min, float max, unsigned int bits)
{
	return min + (float)u * (max - min) / (float)((1UL << bits) - 1UL);
}

static void special(struct mit_frame *f, uint8_t motor_id, uint8_t byte6, uint8_t code)
{
	f->id = mit_id(MIT_MODE_CMD, motor_id);
	f->len = 8;
	memset(f->data, 0xFF, sizeof(f->data));
	f->data[6] = byte6;
	f->data[7] = code;
}

void mit_build_enable(struct mit_frame *f, uint8_t motor_id)
{
	special(f, motor_id, 0xFF, MIT_CODE_ENABLE);
}

void mit_build_stop(struct mit_frame *f, uint8_t motor_id)
{
	special(f, motor_id, 0xFF, MIT_CODE_STOP);
}

void mit_build_set_zero(struct mit_frame *f, uint8_t motor_id)
{
	special(f, motor_id, 0xFF, MIT_CODE_SET_ZERO);
}

void mit_build_clear_faults(struct mit_frame *f, uint8_t motor_id)
{
	special(f, motor_id, 0xFF, MIT_CODE_CLEAR_OR_READ_FAULT);
}

void mit_build_read_faults(struct mit_frame *f, uint8_t motor_id)
{
	special(f, motor_id, 0x00, MIT_CODE_CLEAR_OR_READ_FAULT);
}

void mit_build_set_protocol(struct mit_frame *f, uint8_t motor_id, uint8_t f_cmd)
{
	special(f, motor_id, f_cmd, MIT_CODE_SET_PROTOCOL);
}

void mit_build_control(struct mit_frame *f, uint8_t motor_id, const struct mit_command *cmd)
{
	uint16_t a = mit_float_to_uint(cmd->p, -MIT_P_MAX, MIT_P_MAX, 16);
	uint16_t s = mit_float_to_uint(cmd->v, -MIT_V_MAX, MIT_V_MAX, 12);
	uint16_t k = mit_float_to_uint(cmd->kp, 0.0f, MIT_KP_MAX, 12);
	uint16_t d = mit_float_to_uint(cmd->kd, 0.0f, MIT_KD_MAX, 12);
	uint16_t t = mit_float_to_uint(cmd->t_ff, -MIT_T_MAX, MIT_T_MAX, 12);

	f->id = mit_id(MIT_MODE_CMD, motor_id);
	f->len = 8;
	f->data[0] = (uint8_t)(a >> 8);
	f->data[1] = (uint8_t)a;
	f->data[2] = (uint8_t)(s >> 4);
	f->data[3] = (uint8_t)(((s & 0xFU) << 4) | (k >> 8));
	f->data[4] = (uint8_t)k;
	f->data[5] = (uint8_t)(d >> 4);
	f->data[6] = (uint8_t)(((d & 0xFU) << 4) | (t >> 8));
	f->data[7] = (uint8_t)t;
}

int mit_parse_feedback(const struct mit_frame *f, struct mit_feedback *out)
{
	const uint8_t *b = f->data;

	if (f->len < 8) {
		return -1;
	}
	out->motor_id = b[0];
	out->p = mit_uint_to_float((uint16_t)((b[1] << 8) | b[2]), -MIT_P_MAX, MIT_P_MAX, 16);
	out->v = mit_uint_to_float((uint16_t)((b[3] << 4) | (b[4] >> 4)), -MIT_V_MAX, MIT_V_MAX,
				   12);
	out->t = mit_uint_to_float((uint16_t)(((b[4] & 0xFU) << 8) | b[5]), -MIT_T_MAX, MIT_T_MAX,
				   12);
	/* temperature x10, assumed big-endian signed like the private protocol: VERIFY */
	out->temp_c = (float)(int16_t)((b[6] << 8) | b[7]) / 10.0f;
	return 0;
}

int mit_parse_faults(const struct mit_frame *f, uint8_t *motor_id, uint32_t *faults)
{
	const uint8_t *b = f->data;

	if (f->len < 5) {
		return -1;
	}
	*motor_id = b[0];
	/* bytes 1..4, assumed little-endian like the private fault frame: VERIFY */
	*faults = (uint32_t)b[1] | ((uint32_t)b[2] << 8) | ((uint32_t)b[3] << 16) |
		  ((uint32_t)b[4] << 24);
	return 0;
}

uint8_t mit_faults_to_state(uint32_t faults)
{
	uint8_t out = 0;

	if (faults & MIT_FAULT_OVERTEMP) {
		out |= ST_OVERTEMP;
	}
	if (faults & MIT_FAULT_UNDERVOLTAGE) {
		out |= ST_UNDERVOLTAGE;
	}
	if (faults & (MIT_FAULT_OVERCURRENT_A | MIT_FAULT_OVERCURRENT_B | MIT_FAULT_OVERCURRENT_C)) {
		out |= ST_OVERCURRENT;
	}
	if (faults & MIT_FAULT_UNCALIBRATED) {
		out |= ST_UNCALIBRATED;
	}
	if (faults & MIT_FAULT_OVERLOAD) {
		out |= ST_OVERLOAD;
	}
	return out;
}
