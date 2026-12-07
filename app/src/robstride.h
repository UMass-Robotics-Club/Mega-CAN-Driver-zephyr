/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * Robstride 02 MIT-protocol frames (ROBSTRIDE 02 user manual, section 6). The
 * codec mirrors the reference implementation in udp_protocol/protocol.py
 * (mit_pack, mit_unpack_feedback): the two must agree byte for byte.
 *
 * Pure C, no Zephyr: builds on a PC for the unit tests in ../tests/. The
 * firmware copies rs_frame into a Zephyr struct can_frame with a standard
 * 11-bit ID (no CAN_FRAME_IDE) and no FD flags: classic CAN, 1 Mbit/s.
 *
 * Board -> motor frames (8 data bytes):
 *   control   position(16, big-endian) velocity(12) kp(12) kd(12) torque(12)
 *   enable    FF FF FF FF FF FF FF FC
 *   stop      FF FF FF FF FF FF FF FD
 *   set zero  FF FF FF FF FF FF FF FE
 *   clear     FF FF FF FF FF FF FF FB   (byte 6 = F_CMD = 0xFF)
 *
 * Motor -> board feedback (8 data bytes):
 *   motor ID(8) position(16) velocity(12) torque(12) op flags(8) temperature(12 + 4 flag bits)
 *
 * Unlike the private protocol there is no host ID and no parameter access
 * here: the motor must already be provisioned to the MIT protocol.
 */

#ifndef MEGA_CAN_ROBSTRIDE_H_
#define MEGA_CAN_ROBSTRIDE_H_

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Control ranges (manual section 6). The position span must be exactly
 * symmetric and equal to P_MIN/P_MAX in protocol.py, or every position is skewed.
 */
#define RS_P_MAX  12.57  /* rad */
#define RS_P_MIN  (-12.57)
#define RS_V_MAX  44.0   /* rad/s */
#define RS_V_MIN  (-44.0)
#define RS_KP_MAX 500.0
#define RS_KP_MIN 0.0
#define RS_KD_MAX 5.0
#define RS_KD_MIN 0.0
#define RS_T_MAX  17.0   /* N*m */
#define RS_T_MIN  (-17.0)

/*
 * Standard 11-bit CAN ID of a board -> motor frame: (mode << 8) | motor ID.
 * NOT CONFIRMED against the manual: taken from rs02_mit_helper.py, where the
 * ID is a 3-bit mode field above the 8-bit motor ID and MIT control uses mode 0.
 * Change RS_MIT_ID_MODE here if the manual says otherwise.
 */
#define RS_MIT_ID_MODE 0U

/* Factory default CAN ID (IDs are not changed on this robot) */
#define RS_DEFAULT_MOTOR_ID 0x7F

/* op_flags (feedback byte 6). Same values as PROTO_OP_* in proto.h. */
#define RS_OP_MODE_MASK 0x03U
#define RS_OP_WARNING   (1U << 2) /* feedback bit 4 */
#define RS_OP_FAULT     (1U << 3) /* feedback bit 5 */

/* Mode reported in feedback (op_flags & RS_OP_MODE_MASK) */
enum rs_mode {
	RS_MODE_RESET = 0,
	RS_MODE_CALIBRATION = 1,
	RS_MODE_RUN = 2,
};

/* One classic CAN frame: 11-bit standard ID + up to 8 bytes. */
struct rs_frame {
	uint32_t id;
	uint8_t len;
	uint8_t data[8];
};

/* MIT command: torque = kp*(p - p_act) + kd*(v - v_act) + t_ff */
struct rs_command {
	float p;    /* target position, rad */
	float v;    /* target velocity, rad/s */
	float kp;
	float kd;
	float t_ff; /* feed-forward torque, N*m */
};

struct rs_feedback {
	uint8_t motor_id;
	uint8_t op_flags; /* RS_OP_* | mode */
	float p;          /* rad */
	float v;          /* rad/s */
	float t;          /* N*m */
	float temp_c;     /* winding temperature, deg C */
};

/* Board -> motor. Control values outside the ranges above are clamped. */
void rs_build_control(struct rs_frame *f, uint8_t motor_id, const struct rs_command *cmd);
void rs_build_enable(struct rs_frame *f, uint8_t motor_id);
void rs_build_stop(struct rs_frame *f, uint8_t motor_id);
void rs_build_set_zero(struct rs_frame *f, uint8_t motor_id);
void rs_build_clear_fault(struct rs_frame *f, uint8_t motor_id);

/* Motor -> board. Return 0 on success, -1 if the frame is too short. */
int rs_parse_feedback(const struct rs_frame *f, struct rs_feedback *out);

/*
 * The MIT quantizer, exposed for tests. Same math as _q/_dq in protocol.py:
 * clamp to [lo, hi], map linearly onto 0..2^bits-1, round half to even.
 * NaN maps to 0 (the lower end).
 */
uint16_t rs_quantize(double x, double lo, double hi, unsigned int bits);
double rs_dequantize(uint16_t u, double lo, double hi, unsigned int bits);

#ifdef __cplusplus
}
#endif

#endif /* MEGA_CAN_ROBSTRIDE_H_ */
