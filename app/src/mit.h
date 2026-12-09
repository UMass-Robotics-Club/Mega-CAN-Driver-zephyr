/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * Robstride 02 "MIT protocol" frames (ROBSTRIDE 02 user manual, chapter 6).
 *
 * Pure C, no Zephyr: builds on a PC for the unit tests in ../tests/. The
 * firmware copies mit_frame into a Zephyr struct can_frame WITHOUT the
 * extended-ID flag: classic CAN 2.0A, 11-bit standard ID, 1 Mbit/s.
 *
 *   ID bits 10..8   bits 7..0
 *   [ mode type ]   [ motor CAN ID ]       + 8 data bytes
 *
 * A motor only speaks this after a protocol switch (private type 25 with
 * F_CMD 2, then a power cycle). It goes back with Command 8, F_CMD 0, then a
 * power cycle. The board never sends either switch on its own.
 *
 * Most commands are FF FF FF FF FF FF <F_CMD> <code>; byte 7 picks the
 * command and byte 6 is 0xFF for the plain ones. Stop (FF..FF FD) is
 * Command 8 with F_CMD 0xFF: one wrong byte 6 would turn a stop into a
 * protocol switch, so the tests pin byte 6.
 *
 * Multi-byte values in Command 3 / Response 1 are big-endian (high byte or
 * nibble first), as in the private protocol's control and feedback frames.
 */

#ifndef MEGA_CAN_MIT_H_
#define MEGA_CAN_MIT_H_

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Mode type, ID bits 10..8. The manual shows Commands 1-9 with the plain motor
 * ID in bits 10..0 (so 0), Command 10 (position) with 1 and Command 11
 * (velocity) with 2.
 */
#define MIT_MODE_CMD      0 /* Commands 1-9 */      /* VERIFY ON BENCH */
#define MIT_MODE_POSITION 1 /* Command 10 */         /* VERIFY ON BENCH */
#define MIT_MODE_VELOCITY 2 /* Command 11 */         /* VERIFY ON BENCH */

/* Byte 7 command codes */
#define MIT_CODE_CLEAR_OR_READ_FAULT 0xFB /* Command 5 */
#define MIT_CODE_ENABLE              0xFC /* Command 1 (byte 6 = FF) */
#define MIT_CODE_STOP                0xFD /* Command 2 (byte 6 = FF) */
#define MIT_CODE_SET_ZERO            0xFE /* Command 4 */
#define MIT_CODE_SET_PROTOCOL        0xFD /* Command 8 (byte 6 = F_CMD) */

/* Command 8 / private type 25 F_CMD values (the motor's numbering) */
#define MIT_FCMD_PRIVATE 0
#define MIT_FCMD_CANOPEN 1
#define MIT_FCMD_MIT     2

/* Ranges (manual 6.1, 6.5). Velocity is narrower than the private protocol's 44. */
#define MIT_P_MAX  12.57f /* rad */
#define MIT_V_MAX  33.0f  /* rad/s */
#define MIT_KP_MAX 500.0f
#define MIT_KD_MAX 5.0f
#define MIT_T_MAX  17.0f /* N*m */

/* Command 5 fault word (manual 6.7; bits 4, 5, 16 from the type-21 table) */
#define MIT_FAULT_OVERTEMP      (1UL << 0)
#define MIT_FAULT_DRIVER_IC     (1UL << 1)
#define MIT_FAULT_UNDERVOLTAGE  (1UL << 2)
#define MIT_FAULT_OVERVOLTAGE   (1UL << 3)
#define MIT_FAULT_OVERCURRENT_B (1UL << 4)
#define MIT_FAULT_OVERCURRENT_C (1UL << 5)
#define MIT_FAULT_UNCALIBRATED  (1UL << 7)
#define MIT_FAULT_HARDWARE_ID   (1UL << 8)
#define MIT_FAULT_POS_INIT      (1UL << 9)
#define MIT_FAULT_OVERLOAD      (1UL << 14)
#define MIT_FAULT_OVERCURRENT_A (1UL << 16)

/* One classic CAN frame: 11-bit standard ID + 8 bytes. */
struct mit_frame {
	uint16_t id;
	uint8_t len;
	uint8_t data[8];
};

/* Command 3: t = kp*(p - p_act) + kd*(v - v_act) + t_ff */
struct mit_command {
	float p;    /* rad */
	float v;    /* rad/s */
	float kp;
	float kd;
	float t_ff; /* N*m */
};

/* Response 1. No fault or run/reset mode bits in this frame. */
struct mit_feedback {
	uint8_t motor_id;
	float p;      /* rad */
	float v;      /* rad/s */
	float t;      /* N*m */
	float temp_c; /* winding, deg C */
};

uint16_t mit_id(uint8_t mode, uint8_t motor_id);

/* Board -> motor. Values outside the ranges above are clamped. */
void mit_build_enable(struct mit_frame *f, uint8_t motor_id);
void mit_build_stop(struct mit_frame *f, uint8_t motor_id);
void mit_build_set_zero(struct mit_frame *f, uint8_t motor_id);
void mit_build_control(struct mit_frame *f, uint8_t motor_id, const struct mit_command *cmd);
void mit_build_clear_faults(struct mit_frame *f, uint8_t motor_id);
void mit_build_read_faults(struct mit_frame *f, uint8_t motor_id);
/* Command 8. Bench tool only; takes effect after a power cycle. */
void mit_build_set_protocol(struct mit_frame *f, uint8_t motor_id, uint8_t f_cmd);

/*
 * Motor -> board. Return 0 on success, -1 if the frame is too short.
 * Response 1 and the Command 5 fault reply cannot be told apart by their bytes;
 * the caller decides from what it sent last.
 */
int mit_parse_feedback(const struct mit_frame *f, struct mit_feedback *out);
int mit_parse_faults(const struct mit_frame *f, uint8_t *motor_id, uint32_t *faults);

/*
 * Fault word -> the 6 state fault bits (same order as FAULT_* in protocol.py and
 * RS_FAULT_* in robstride.h). Lossy: driver IC, overvoltage, hardware ID and
 * position-init faults have no bit; the caller still reports MOTOR_FAULT.
 */
uint8_t mit_faults_to_state(uint32_t faults);

/* Linear [min, max] <-> 0..2^bits-1, rounded; NaN and below-range -> 0. */
uint16_t mit_float_to_uint(float x, float min, float max, unsigned int bits);
float mit_uint_to_float(uint16_t u, float min, float max, unsigned int bits);

#ifdef __cplusplus
}
#endif

#endif /* MEGA_CAN_MIT_H_ */
