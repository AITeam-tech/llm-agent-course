#ifndef CONTROLLER_H
#define CONTROLLER_H
#include <stdbool.h>
#include <stdint.h>
/* Caller supplies monotonic milliseconds; call at least every 100 ms.
 * All thresholds are hardware-qualified configuration, not inferred constants. */
typedef enum { LED_OFF, LED_RED, LED_YELLOW, LED_GREEN } Led;
typedef enum { FAULT_NONE, FAULT_CONFIG, FAULT_TIMING, FAULT_SENSOR,
               FAULT_HOT, FAULT_BATTERY, FAULT_POWER, FAULT_TIMEOUT } Fault;
typedef struct {
    uint16_t battery_stop_mv, battery_start_mv;
    int16_t overtemp_dC; /* tenths of degree C */
    uint32_t max_run_ms;
    bool hardware_verified; /* false until bench acceptance */
} Config;
typedef struct {
    bool key_down, usb_present, charge_full;
    bool sensor_valid, battery_valid, power_fault;
    uint16_t sensor_age_ms, battery_age_ms, battery_mv;
    uint8_t soc_percent; /* calibrated estimate, NOT raw voltage percentage */
    int16_t temperature_dC;
} Inputs;
typedef struct {
    bool heat_enable;
    Led led;
    uint8_t level; /* 0 off; 1..3 = 45/50/55 C */
    Fault fault;
} Outputs;
typedef struct {
    Config cfg;
    uint32_t last_ms, raw_since, pressed_since, run_since, ui_since;
    bool initialized, raw_key, stable_key, long_sent, key_armed;
    bool running, heating;
    uint8_t level, ui; /* 0 none, 1 SOC, 2 low battery */
    Fault fault;
} Controller;
void controller_init(Controller *c, Config cfg);
Outputs controller_step(Controller *c, uint32_t now_ms, Inputs in);
#endif
