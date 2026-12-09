/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * The four Robstride motors, one per CAN bus (motor i on can<i>).
 * Each motor speaks either the Robstride private protocol (29-bit IDs) or the
 * MIT protocol (11-bit IDs), chosen per slot by the Jetson (protocol v4).
 * One protocol tick = at most one CAN frame per motor; the motor answers each
 * frame (type 2 feedback / MIT Response 1), collected here.
 */

#ifndef MEGA_CAN_MOTORS_H_
#define MEGA_CAN_MOTORS_H_

#include <stdbool.h>
#include <zephyr/kernel.h>

#include "proto.h"

/* Start the buses and set each motor's CAN_TIMEOUT (motor-side watchdog). */
int motors_init(void);

/*
 * One tick. cmd[i] is motor i's slot from the command packet. While !armed,
 * MODE_RUN is treated as MODE_OFF. A slot's proto/can_id only change while both
 * its current and its new mode are OFF; otherwise the old values stay, the slot
 * is held OFF this tick and PROTO_FLAG_PROTO_REJECTED is returned.
 * Returns state flags to OR into the reply (0 or PROTO_FLAG_PROTO_REJECTED).
 */
uint32_t motors_apply(const struct proto_cmd_motor cmd[PROTO_NUM_MOTORS], bool armed);

/* Stop every motor (watchdog trip). */
void motors_all_off(void);

/* Wait until every motor sent in the last tick has answered, or timeout. */
void motors_wait_feedback(k_timeout_t timeout);

/* Latest motor feedback and CAN bus health, in protocol form. */
void motors_fill_state(struct proto_st_motor motor[PROTO_NUM_MOTORS],
		       struct proto_st_bus bus[PROTO_NUM_BUSES]);

#endif /* MEGA_CAN_MOTORS_H_ */
