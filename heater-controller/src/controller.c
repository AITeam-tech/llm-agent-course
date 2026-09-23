#include "controller.h"
#include <string.h>
static const int16_t targets[] = {0, 450, 500, 550};
static const Led levels[] = {LED_OFF, LED_GREEN, LED_YELLOW, LED_RED};
void controller_init(Controller *c, Config cfg) {
    memset(c, 0, sizeof(*c));
    c->cfg = cfg;
    if (!cfg.hardware_verified || !cfg.battery_stop_mv ||
        cfg.battery_start_mv <= cfg.battery_stop_mv ||
        cfg.overtemp_dC <= 550 || !cfg.max_run_ms ||
        cfg.max_run_ms > 86400000u) c->fault = FAULT_CONFIG;
}
static void trip(Controller *c, Fault f) {
    if (c->fault == FAULT_NONE) c->fault = f;
    c->running = false;
    c->heating = false;
    c->level = 0;
}
Outputs controller_step(Controller *c, uint32_t now, Inputs in) {
    bool short_event = false, long_event = false;
    if (!c->initialized) {
        c->initialized = true;
        c->last_ms = c->raw_since = now;
        c->raw_key = in.key_down;
        /* A held key at boot must be released before it can start heating. */
        c->key_armed = !in.key_down;
    } else if ((uint32_t)(now - c->last_ms) > 100u) {
        trip(c, FAULT_TIMING);
    }
    c->last_ms = now;
    if (in.key_down != c->raw_key) {
        c->raw_key = in.key_down;
        c->raw_since = now;
    }
    if (c->raw_key != c->stable_key && now - c->raw_since >= 30u) {
        c->stable_key = c->raw_key;
        if (c->stable_key) {
            c->pressed_since = now;
            c->long_sent = false;
        } else {
            short_event = c->key_armed && !c->long_sent;
            c->key_armed = true;
        }
    }
    if (!c->raw_key && !c->stable_key && now - c->raw_since >= 30u)
        c->key_armed = true;
    if (c->stable_key && c->raw_key && c->key_armed && !c->long_sent &&
        now - c->pressed_since >= 3000u) {
        c->long_sent = true;
        long_event = true;
    }
    /* Evaluate faults before any command, including a request to start. */
    if (!in.sensor_valid || in.sensor_age_ms > 200u) trip(c, FAULT_SENSOR);
    if (!in.battery_valid || in.battery_age_ms > 200u || in.soc_percent > 100u)
        trip(c, FAULT_BATTERY);
    if (in.temperature_dC >= c->cfg.overtemp_dC) trip(c, FAULT_HOT);
    if (in.power_fault) trip(c, FAULT_POWER);
    if (c->running && now - c->run_since >= c->cfg.max_run_ms)
        trip(c, FAULT_TIMEOUT);
    if (c->running && in.battery_mv <= c->cfg.battery_stop_mv) {
        c->running = c->heating = false;
        c->level = 0;
        c->ui = 2;
        c->ui_since = now;
    }
    if (in.usb_present) {
        c->running = c->heating = false;
        c->level = c->ui = 0;
    }
    if (c->fault == FAULT_NONE && !in.usb_present) {
        if (long_event) {
            if (c->running) {
                c->running = c->heating = false;
                c->level = c->ui = 0;
            } else if (in.battery_mv >= c->cfg.battery_start_mv) {
                c->running = true;
                c->level = 1;
                c->run_since = now;
                c->ui = 0;
            } else {
                c->ui = 2;
                c->ui_since = now;
            }
        }
        if (short_event) {
            if (c->running && c->level < 3) ++c->level;
            c->ui = in.battery_mv < c->cfg.battery_start_mv ? 2 : 1;
            c->ui_since = now;
        }
    }
    if (c->running && c->fault == FAULT_NONE && !in.usb_present) {
        if (in.temperature_dC >= targets[c->level]) c->heating = false;
        else if (in.temperature_dC <= targets[c->level] - 10) c->heating = true;
    } else c->heating = false;
    Led led = c->running ? levels[c->level] : LED_OFF;
    uint32_t age = now - c->ui_since;
    if (c->ui == 1 && age < 2000u)
        led = in.soc_percent < 60 ? LED_RED :
              in.soc_percent < 80 ? LED_YELLOW : LED_GREEN;
    else if (c->ui == 2 && age < 1500u)
        led = age % 500u < 250u ? LED_RED : LED_OFF;
    else c->ui = 0;
    if (in.usb_present) led = in.charge_full ? LED_GREEN :
        (now % 1000u < 500u ? LED_RED : LED_OFF);
    if (c->fault != FAULT_NONE) led = now % 250u < 125u ? LED_RED : LED_OFF;
    return (Outputs){c->heating, led, c->level, c->fault};
}
