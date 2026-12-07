/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * Robstride 02 MIT-protocol frames. See robstride.h for the frame layout.
 */

#include "robstride.h"

#include <string.h>

static uint32_t rs_id(uint8_t motor_id)
{
	return ((RS_MIT_ID_MODE & 0x7U) << 8) | motor_id;
}

static void rs_frame_const(struct rs_frame *f, uint8_t motor_id, uint8_t last_byte)
{
	f->id = rs_id(motor_id);
	f->len = 8;
	memset(f->data, 0xFF, 7);
	f->data[7] = last_byte;
}

uint16_t rs_quantize(double x, double lo, double hi, unsigned int bits)
{
	double top = (double)((1UL << bits) - 1UL);
	double v;
	uint32_t i;
	double frac;

	if (!(x > lo)) { /* also catches NaN */
		return 0;
	}
	if (x >= hi) {
		return (uint16_t)top;
	}
	v = (x - lo) * top / (hi - lo);
	/* round half to even, like Python's round() in protocol.py */
	i = (uint32_t)v;
	frac = v - (double)i;
	if (frac > 0.5 || (frac == 0.5 && (i & 1U))) {
		i++;
	}
	return (uint16_t)i;
}

double rs_dequantize(uint16_t u, double lo, double hi, unsigned int bits)
{
	return lo + u * (hi - lo) / (double)((1UL << bits) - 1UL);
}

void rs_build_control(struct rs_frame *f, uint8_t motor_id, const struct rs_command *cmd)
{
	uint16_t a = rs_quantize(cmd->p, RS_P_MIN, RS_P_MAX, 16);
	uint16_t s = rs_quantize(cmd->v, RS_V_MIN, RS_V_MAX, 12);
	uint16_t k = rs_quantize(cmd->kp, RS_KP_MIN, RS_KP_MAX, 12);
	uint16_t d = rs_quantize(cmd->kd, RS_KD_MIN, RS_KD_MAX, 12);
	uint16_t t = rs_quantize(cmd->t_ff, RS_T_MIN, RS_T_MAX, 12);

	f->id = rs_id(motor_id);
	f->len = 8;
	f->data[0] = (uint8_t)(a >> 8);
	f->data[1] = (uint8_t)(a & 0xFF);
	f->data[2] = (uint8_t)(s >> 4);
	f->data[3] = (uint8_t)(((s & 0xF) << 4) | (k >> 8));
	f->data[4] = (uint8_t)(k & 0xFF);
	f->data[5] = (uint8_t)(d >> 4);
	f->data[6] = (uint8_t)(((d & 0xF) << 4) | (t >> 8));
	f->data[7] = (uint8_t)(t & 0xFF);
}

void rs_build_enable(struct rs_frame *f, uint8_t motor_id)
{
	rs_frame_const(f, motor_id, 0xFC);
}

void rs_build_stop(struct rs_frame *f, uint8_t motor_id)
{
	rs_frame_const(f, motor_id, 0xFD);
}

void rs_build_set_zero(struct rs_frame *f, uint8_t motor_id)
{
	rs_frame_const(f, motor_id, 0xFE);
}

void rs_build_clear_fault(struct rs_frame *f, uint8_t motor_id)
{
	rs_frame_const(f, motor_id, 0xFB); /* F_CMD (byte 6) stays 0xFF */
}

int rs_parse_feedback(const struct rs_frame *f, struct rs_feedback *out)
{
	const uint8_t *d = f->data;
	uint16_t a, s, q;

	if (f->len < 8) {
		return -1;
	}

	a = (uint16_t)((d[1] << 8) | d[2]);
	s = (uint16_t)((d[3] << 4) | (d[4] >> 4));
	q = (uint16_t)(((d[4] & 0xF) << 8) | d[5]);

	out->motor_id = d[0];
	out->op_flags = (uint8_t)((d[6] >> 6) & RS_OP_MODE_MASK);
	if (d[6] & 0x10) {
		out->op_flags |= RS_OP_WARNING;
	}
	if (d[6] & 0x20) {
		out->op_flags |= RS_OP_FAULT;
	}
	out->p = (float)rs_dequantize(a, RS_P_MIN, RS_P_MAX, 16);
	out->v = (float)rs_dequantize(s, RS_V_MIN, RS_V_MAX, 12);
	out->t = (float)rs_dequantize(q, RS_T_MIN, RS_T_MAX, 12);
	out->temp_c = (float)(((d[6] & 0xF) << 8) | d[7]) / 10.0f;
	return 0;
}
