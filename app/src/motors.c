/*
 * Copyright (c) 2026
 * SPDX-License-Identifier: Apache-2.0
 *
 * Robstride motors on can0..can3. See motors.h.
 *
 * Each slot speaks the Robstride private protocol (robstride.c, 29-bit IDs) or
 * the MIT protocol (mit.c, 11-bit IDs), as the Jetson sets in the command slot
 * (protocol v4). Boot default: private, CAN ID 0x7F.
 *
 * Frame per motor per tick (the motor answers each one):
 *   OFF       -> stop. Keeps feedback flowing while off.
 *   RUN       -> first tick: enable; after that: control
 *   SET_ZERO  -> stop until the motor is not running, then one set-zero.
 *                Never zeroes a running motor: with position gains active,
 *                moving the zero makes it jump.
 * MIT feedback carries no fault bits, so every MIT_FAULT_POLL_TICKS ticks an
 * MIT motor's stop/control frame is replaced by a Command 5 fault read.
 *
 * Never sent from here: private type 22/25 or MIT Command 8 (protocol switch,
 * parameter save). Those are bench-tool only.
 */

#include "motors.h"

#include <string.h>

#include <zephyr/device.h>
#include <zephyr/drivers/can.h>
#include <zephyr/logging/log.h>

#include "mit.h"
#include "robstride.h"

LOG_MODULE_REGISTER(motors, LOG_LEVEL_INF);

#define HOST_ID              RS_DEFAULT_HOST_ID
#define MOTOR_CAN_TIMEOUT    100U /* ms: motor resets itself if CAN goes quiet */
#define FEEDBACK_STALE_MS    50
#define INIT_REPLY_TIMEOUT   K_MSEC(20)
#define MIT_FAULT_POLL_TICKS 20 /* 10 Hz at 200 packets/s */

/* Latest feedback, either protocol, in one form (written in the RX callbacks). */
struct feedback {
	uint8_t faults;  /* state fault bits (RS_FAULT_* order) */
	bool fault_any;  /* any fault, including ones with no state bit */
	bool rs_running; /* private only: motor reports run mode */
	float p, v, t, temp_c;
};

struct motor {
	const struct device *dev;
	uint8_t bus;
	/* protocol and ID: written by the main thread under fb_lock, read by RX */
	uint8_t proto;
	uint8_t can_id;
	/* tick state (main thread only) */
	uint8_t applied_mode; /* mode applied on the last tick */
	bool enabled;
	bool zeroed;
	uint32_t tick;
	/* feedback (written in the CAN RX callbacks) */
	struct feedback fb;
	int64_t fb_time_ms; /* 0 = never */
};

/* Motor i on can<i>, factory ID 0x7F (IDs never changed, per Joa 2026-09-28). */
static struct motor motors[PROTO_NUM_MOTORS] = {
	{.dev = DEVICE_DT_GET(DT_NODELABEL(can0)), .bus = 0, .can_id = RS_DEFAULT_MOTOR_ID},
	{.dev = DEVICE_DT_GET(DT_NODELABEL(can1)), .bus = 1, .can_id = RS_DEFAULT_MOTOR_ID},
	{.dev = DEVICE_DT_GET(DT_NODELABEL(can2)), .bus = 2, .can_id = RS_DEFAULT_MOTOR_ID},
	{.dev = DEVICE_DT_GET(DT_NODELABEL(can3)), .bus = 3, .can_id = RS_DEFAULT_MOTOR_ID},
};

/*
 * Per-slot joint soft limits on the commanded position (rad, motor encoder).
 * The Jetson's p_des is clamped into [lo, hi] before it reaches the motor, so a bad
 * command can never drive a joint into its end stop. Measured by hand on the bench
 * (2026-12-02, docs/CAN_AND_LEG_BRINGUP.md): the leg on can2 is fully closed at 2.457
 * and fully open at 4.309 rad; limits keep ~0.1 rad clear of each stop. Slots not yet
 * measured keep the motor's own +-4 pi. Re-measure after any set-zero or remount.
 */
static const struct {
	float lo;
	float hi;
} joint_limits[PROTO_NUM_MOTORS] = {
	{-12.566f, 12.566f}, /* slot 0, can0: not measured */
	{-12.566f, 12.566f}, /* slot 1, can1: not measured */
	{2.56f, 4.21f},      /* slot 2, can2 (header CAN3): leg measured 2026-12-02 */
	{-12.566f, 12.566f}, /* slot 3, can3: not measured */
};

/* Bus health for all six controllers (unused ones report zeros). */
static const struct device *const bus_devs[PROTO_NUM_BUSES] = {
	DEVICE_DT_GET(DT_NODELABEL(can0)), DEVICE_DT_GET(DT_NODELABEL(can1)),
	DEVICE_DT_GET(DT_NODELABEL(can2)), DEVICE_DT_GET(DT_NODELABEL(can3)),
	NULL, NULL,
};

static struct k_spinlock fb_lock;
static atomic_t replied;       /* bit i = motor i answered this tick */
static atomic_t fault_pending; /* bit i = motor i's next MIT reply is a fault reply */
static uint32_t expected;      /* bits of motors sent to this tick */
static K_SEM_DEFINE(reply_sem, 0, K_SEM_MAX_LIMIT);

static void got_reply(struct motor *m)
{
	atomic_set_bit(&replied, m - motors);
	k_sem_give(&reply_sem);
}

/* Private protocol: type 2 feedback, extended ID. */
static void rx_rs(const struct device *dev, struct can_frame *frame, void *user_data)
{
	struct motor *m = user_data;
	struct rs_frame rf = {.id = frame->id, .len = frame->dlc};
	struct rs_feedback fb;

	ARG_UNUSED(dev);
	memcpy(rf.data, frame->data, sizeof(rf.data));
	if (rs_parse_feedback(&rf, &fb) != 0) {
		return;
	}

	k_spinlock_key_t key = k_spin_lock(&fb_lock);

	if (m->proto != PROTO_RS_PRIVATE || fb.motor_id != m->can_id) {
		k_spin_unlock(&fb_lock, key);
		return;
	}
	m->fb = (struct feedback){
		.faults = fb.faults,
		.fault_any = fb.faults != 0,
		.rs_running = fb.mode == RS_MODE_RUN,
		.p = fb.p, .v = fb.v, .t = fb.t, .temp_c = fb.temp_c,
	};
	m->fb_time_ms = k_uptime_get();
	k_spin_unlock(&fb_lock, key);
	got_reply(m);
}

/*
 * MIT protocol: Response 1 (feedback) or the Command 5 fault reply, standard ID.
 * Their bytes look alike, so fault_pending says which one this is. Response 2
 * (MCU UID) comes with the motor's own ID as the frame ID and is ignored.
 */
static void rx_mit(const struct device *dev, struct can_frame *frame, void *user_data)
{
	struct motor *m = user_data;
	int i = m - motors;
	struct mit_frame mf = {.id = (uint16_t)frame->id, .len = frame->dlc};

	ARG_UNUSED(dev);
	memcpy(mf.data, frame->data, sizeof(mf.data));

	k_spinlock_key_t key = k_spin_lock(&fb_lock);

	if (m->proto != PROTO_MIT || frame->id == m->can_id || mf.data[0] != m->can_id) {
		k_spin_unlock(&fb_lock, key);
		return;
	}
	if (atomic_test_and_clear_bit(&fault_pending, i)) {
		uint8_t id;
		uint32_t word;

		if (mit_parse_faults(&mf, &id, &word) == 0) {
			m->fb.faults = mit_faults_to_state(word);
			m->fb.fault_any = word != 0;
			m->fb_time_ms = k_uptime_get();
		}
	} else {
		struct mit_feedback fb;

		if (mit_parse_feedback(&mf, &fb) != 0) {
			k_spin_unlock(&fb_lock, key);
			return;
		}
		m->fb.p = fb.p;
		m->fb.v = fb.v;
		m->fb.t = fb.t;
		m->fb.temp_c = fb.temp_c;
		m->fb_time_ms = k_uptime_get();
	}
	k_spin_unlock(&fb_lock, key);
	got_reply(m);
}

static void tx_done(const struct device *dev, int error, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(error);
	ARG_UNUSED(user_data);
}

/*
 * async: returns once queued, so the four buses go out in parallel. K_NO_WAIT: a bus whose
 * TX slots are full (no motor ACKs, so the controller keeps retrying) must not stall the
 * others. With K_MSEC(1) and no motors, each tick took ~6 ms (bench 2026-12-02); now that
 * motor just misses this tick and is reported as not replying.
 */
static int send_raw(struct motor *m, uint32_t id, uint8_t flags, const uint8_t *data, uint8_t len)
{
	struct can_frame f = {.id = id, .dlc = len, .flags = flags};

	memcpy(f.data, data, len);
	return can_send(m->dev, &f, K_NO_WAIT, tx_done, NULL);
}

static int send_rs(struct motor *m, const struct rs_frame *rf)
{
	return send_raw(m, rf->id, CAN_FRAME_IDE, rf->data, rf->len); /* 2.0B, 29-bit; never FD */
}

static int send_mit(struct motor *m, const struct mit_frame *mf)
{
	return send_raw(m, mf->id, 0, mf->data, mf->len); /* 2.0A, 11-bit; never FD */
}

static int send_stop(struct motor *m)
{
	if (m->proto == PROTO_MIT) {
		struct mit_frame mf;

		mit_build_stop(&mf, m->can_id);
		return send_mit(m, &mf);
	}

	struct rs_frame rf;

	rs_build_stop(&rf, HOST_ID, m->can_id, false);
	return send_rs(m, &rf);
}

int motors_init(void)
{
	const struct can_filter rs_feedback = {
		.id = HOST_ID, /* type 2 feedback: bits 7..0 = host ID */
		.mask = 0xFF,
		.flags = CAN_FILTER_IDE,
	};
	/*
	 * MIT replies use the motor's host ID (undocumented default, Cmd 9 changes it) as
	 * their 11-bit ID, so take every standard frame on the bus and match on data byte 0.
	 * Fine while each bus has one motor. VERIFY the host ID on the bench and tighten.
	 */
	const struct can_filter mit_any = {
		.id = 0,
		.mask = 0,
		.flags = 0,
	};
	struct rs_frame rf;

	for (int i = 0; i < PROTO_NUM_MOTORS; i++) {
		struct motor *m = &motors[i];

		m->proto = PROTO_RS_PRIVATE;
		if (!device_is_ready(m->dev) || can_set_mode(m->dev, CAN_MODE_NORMAL) != 0 ||
		    can_start(m->dev) != 0) {
			LOG_ERR("can%u failed to start", m->bus);
			m->dev = NULL;
			continue;
		}
		if (can_add_rx_filter(m->dev, rx_rs, m, &rs_feedback) < 0) {
			LOG_ERR("can%u: no RX filter (private)", m->bus);
		}
		if (can_add_rx_filter(m->dev, rx_mit, m, &mit_any) < 0) {
			LOG_ERR("can%u: no RX filter (MIT)", m->bus);
		}

		/*
		 * Motor-side watchdog. Lost at power-off, so set on every boot. Private protocol
		 * only: a motor already switched to MIT ignores this and logs "no answer" (it needs
		 * CAN_TIMEOUT saved with type 22 before the switch, see docs/MCAN_V4_MIT_CHANGES.md).
		 */
		rs_build_param_write_u32(&rf, HOST_ID, m->can_id, RS_PARAM_CAN_TIMEOUT,
					 MOTOR_CAN_TIMEOUT * RS_CAN_TIMEOUT_PER_MS);
		atomic_clear(&replied);
		send_rs(m, &rf);
		k_sem_take(&reply_sem, INIT_REPLY_TIMEOUT);
		if (atomic_test_bit(&replied, i)) {
			LOG_INF("motor %d (can%u, id 0x%02x): answered, CAN_TIMEOUT %u ms", i,
				m->bus, m->can_id, MOTOR_CAN_TIMEOUT);
		} else {
			LOG_WRN("motor %d (can%u, id 0x%02x): no answer (private protocol)", i,
				m->bus, m->can_id);
		}
	}
	return 0;
}

/*
 * proto/can_id from the command slot. Returns false (and changes nothing) if the
 * slot asks for a change it may not have right now.
 */
static bool update_protocol(struct motor *m, int i, const struct proto_cmd_motor *c)
{
	uint8_t want_id = (c->can_id == PROTO_CAN_ID_DEFAULT) ? RS_DEFAULT_MOTOR_ID : c->can_id;

	if (c->proto == m->proto && want_id == m->can_id) {
		return true;
	}
	if (c->proto > PROTO_MIT || m->applied_mode != PROTO_MODE_OFF ||
	    c->mode != PROTO_MODE_OFF) {
		return false;
	}

	k_spinlock_key_t key = k_spin_lock(&fb_lock);

	m->proto = c->proto;
	m->can_id = want_id;
	memset(&m->fb, 0, sizeof(m->fb));
	m->fb_time_ms = 0; /* no reply until the motor answers in the new protocol */
	atomic_clear_bit(&fault_pending, i);
	k_spin_unlock(&fb_lock, key);

	m->enabled = false;
	m->zeroed = false;
	LOG_INF("motor %d (can%u): now %s, id 0x%02x", i, m->bus,
		m->proto == PROTO_MIT ? "MIT" : "private", m->can_id);
	return true;
}

enum action { ACT_STOP, ACT_ENABLE, ACT_CONTROL, ACT_ZERO };

uint32_t motors_apply(const struct proto_cmd_motor cmd[PROTO_NUM_MOTORS], bool armed)
{
	uint32_t flags = 0;

	atomic_clear(&replied);
	k_sem_reset(&reply_sem);
	expected = 0;

	for (int i = 0; i < PROTO_NUM_MOTORS; i++) {
		struct motor *m = &motors[i];
		uint8_t mode = cmd[i].mode;
		enum action act;

		if (m->dev == NULL) {
			continue;
		}
		if (!update_protocol(m, i, &cmd[i])) {
			flags |= PROTO_FLAG_PROTO_REJECTED;
			mode = PROTO_MODE_OFF;
		}
		if (mode == PROTO_MODE_RUN && !armed) {
			mode = PROTO_MODE_OFF;
		}
		if (mode != PROTO_MODE_SET_ZERO) {
			m->zeroed = false;
		}

		switch (mode) {
		case PROTO_MODE_RUN:
			act = m->enabled ? ACT_CONTROL : ACT_ENABLE;
			m->enabled = true;
			break;

		case PROTO_MODE_SET_ZERO: {
			/* MIT feedback has no run/reset mode: "not running" = stopped since enable */
			k_spinlock_key_t key = k_spin_lock(&fb_lock);
			bool running = m->proto == PROTO_RS_PRIVATE && m->fb.rs_running;

			k_spin_unlock(&fb_lock, key);
			if (!m->zeroed && !m->enabled && !running) {
				act = ACT_ZERO;
				m->zeroed = true;
			} else {
				act = ACT_STOP;
				m->enabled = false;
			}
			break;
		}

		case PROTO_MODE_OFF:
		default:
			mode = PROTO_MODE_OFF;
			act = ACT_STOP;
			m->enabled = false;
			break;
		}
		m->applied_mode = mode;

		float p = cmd[i].p_des;

		p = (p < joint_limits[i].lo) ? joint_limits[i].lo : p;
		p = (p > joint_limits[i].hi) ? joint_limits[i].hi : p;

		int ret;

		if (m->proto == PROTO_MIT) {
			struct mit_frame mf;
			bool poll = ((m->tick++ + (uint32_t)i * (MIT_FAULT_POLL_TICKS / 4)) %
				     MIT_FAULT_POLL_TICKS) == 0;

			if (poll && (act == ACT_STOP || act == ACT_CONTROL)) {
				mit_build_read_faults(&mf, m->can_id);
				atomic_set_bit(&fault_pending, i);
			} else if (act == ACT_ENABLE) {
				mit_build_enable(&mf, m->can_id);
			} else if (act == ACT_ZERO) {
				mit_build_set_zero(&mf, m->can_id);
			} else if (act == ACT_CONTROL) {
				const struct mit_command c = {
					.p = p, .v = cmd[i].v_des, .kp = cmd[i].kp,
					.kd = cmd[i].kd, .t_ff = cmd[i].tau_ff,
				};

				mit_build_control(&mf, m->can_id, &c); /* clamps, vel +-33 */
			} else {
				mit_build_stop(&mf, m->can_id);
			}
			ret = send_mit(m, &mf);
			if (ret != 0) {
				atomic_clear_bit(&fault_pending, i);
			}
		} else {
			struct rs_frame rf;

			if (act == ACT_ENABLE) {
				rs_build_enable(&rf, HOST_ID, m->can_id);
			} else if (act == ACT_ZERO) {
				rs_build_set_zero(&rf, HOST_ID, m->can_id);
			} else if (act == ACT_CONTROL) {
				const struct rs_command c = {
					.p = p, .v = cmd[i].v_des, .kp = cmd[i].kp,
					.kd = cmd[i].kd, .t_ff = cmd[i].tau_ff,
				};

				rs_build_control(&rf, m->can_id, &c); /* clamps, vel +-44 */
			} else {
				rs_build_stop(&rf, HOST_ID, m->can_id, false);
			}
			ret = send_rs(m, &rf);
		}

		if (ret == 0) {
			expected |= BIT(i);
		}
	}
	return flags;
}

void motors_all_off(void)
{
	for (int i = 0; i < PROTO_NUM_MOTORS; i++) {
		struct motor *m = &motors[i];

		if (m->dev == NULL) {
			continue;
		}
		atomic_clear_bit(&fault_pending, i);
		send_stop(m); /* MIT: FF..FF FD; private: type 4 */
		m->enabled = false;
		m->applied_mode = PROTO_MODE_OFF;
	}
}

void motors_wait_feedback(k_timeout_t timeout)
{
	k_timepoint_t end = sys_timepoint_calc(timeout);

	while (((uint32_t)atomic_get(&replied) & expected) != expected) {
		if (k_sem_take(&reply_sem, sys_timepoint_timeout(end)) != 0) {
			break;
		}
	}
}

static uint8_t bus_state(enum can_state s)
{
	switch (s) {
	case CAN_STATE_ERROR_WARNING:
		return 1;
	case CAN_STATE_ERROR_PASSIVE:
		return 2;
	case CAN_STATE_BUS_OFF:
		return 3;
	default:
		return 0;
	}
}

void motors_fill_state(struct proto_st_motor motor[PROTO_NUM_MOTORS],
		       struct proto_st_bus bus[PROTO_NUM_BUSES])
{
	int64_t now = k_uptime_get();

	for (int i = 0; i < PROTO_NUM_MOTORS; i++) {
		struct motor *m = &motors[i];
		struct proto_st_motor *o = &motor[i];
		k_spinlock_key_t key = k_spin_lock(&fb_lock);
		struct feedback fb = m->fb;
		int64_t t = m->fb_time_ms;
		uint8_t proto = m->proto;

		k_spin_unlock(&fb_lock, key);

		o->bus = m->bus;
		o->can_id = m->can_id;
		o->faults = fb.faults;
		o->position = fb.p;
		o->velocity = fb.v;
		o->torque = fb.t;
		o->temperature_c = fb.temp_c;
		if (m->dev == NULL || t == 0 || now - t > FEEDBACK_STALE_MS) {
			o->status = PROTO_MOTOR_NO_REPLY;
		} else if (fb.fault_any) {
			o->status = PROTO_MOTOR_FAULT;
		} else if (proto == PROTO_MIT ? m->enabled : fb.rs_running) {
			o->status = PROTO_MOTOR_RUNNING;
		} else {
			o->status = PROTO_MOTOR_OFF;
		}
	}

	for (int i = 0; i < PROTO_NUM_BUSES; i++) {
		struct can_bus_err_cnt err = {0};
		enum can_state s = CAN_STATE_STOPPED;

		memset(&bus[i], 0, sizeof(bus[i]));
		if (bus_devs[i] != NULL && can_get_state(bus_devs[i], &s, &err) == 0) {
			bus[i].state = bus_state(s);
			bus[i].tx_err = err.tx_err_cnt;
			bus[i].rx_err = err.rx_err_cnt;
		}
	}
}
