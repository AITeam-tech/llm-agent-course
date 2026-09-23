#include "controller.h"
#include <assert.h>
#include <stdio.h>
static Controller c;
static Inputs in;
static Outputs out;
static uint32_t now;
static void advance(unsigned ms) {
    assert(ms % 10 == 0);
    for (unsigned i = 0; i < ms; i += 10) {
        now += 10;
        out = controller_step(&c, now, in);
    }
}
static void reset_at(uint32_t start) {
    /* Synthetic configuration for host tests ONLY; not board specifications. */
    controller_init(&c, (Config){3000, 3300, 600, 3600000, true});
    in = (Inputs){.sensor_valid=true, .battery_valid=true,
        .battery_mv=3800, .soc_percent=75, .temperature_dC=250};
    now = start;
    out = controller_step(&c, now, in);
    advance(40);
}
static void click(void) {
    in.key_down = true; advance(100);
    in.key_down = false; advance(100);
}
static void hold(void) {
    in.key_down = true; advance(3100);
    in.key_down = false; advance(100);
}
int main(void) {
    reset_at(0); assert(!out.heat_enable);
    in.key_down=true; advance(20); in.key_down=false; advance(50);
    assert(out.level==0 && out.led==LED_OFF);
    in.key_down=true; advance(3030); assert(out.level==0);
    advance(10); assert(out.level==1 && out.heat_enable);
    in.key_down=false; advance(100); assert(out.level==1);
    in.temperature_dC=450; advance(10); assert(!out.heat_enable);
    in.temperature_dC=445; advance(10); assert(!out.heat_enable);
    in.temperature_dC=440; advance(10); assert(out.heat_enable);
    click(); assert(out.level==2 && out.led==LED_YELLOW);
    click(); assert(out.level==3); click(); assert(out.level==3);
    advance(2000); assert(out.led==LED_RED);
    hold(); assert(out.level==0 && !out.heat_enable);
    in.soc_percent=59; click(); assert(out.led==LED_RED);
    in.soc_percent=60; click(); assert(out.led==LED_YELLOW);
    in.soc_percent=80; click(); assert(out.led==LED_GREEN);
    reset_at(0); hold(); in.usb_present=true; advance(10);
    assert(!out.heat_enable && out.level==0);
    in.charge_full=true; advance(10); assert(out.led==LED_GREEN);
    hold(); assert(out.level==0);
    in.usb_present=false; advance(10); assert(!out.heat_enable);
    reset_at(0); in.battery_mv=3200; hold(); assert(!out.heat_enable);
    /* Verify all six half-periods of the low-battery three-flash UI. */
    c.ui=2; c.ui_since=now;
    for (unsigned i=0; i<6; ++i) {
        out=controller_step(&c,now,in);
        assert(out.led==(i%2 ? LED_OFF : LED_RED));
        advance(250);
    }
    assert(out.led==LED_OFF);
    reset_at(0); hold(); in.battery_mv=3000; advance(10);
    assert(!out.heat_enable && out.level==0);
    in.battery_mv=3800; advance(100); assert(!out.heat_enable);
    reset_at(0); hold(); in.sensor_valid=false; advance(10);
    assert(out.fault==FAULT_SENSOR && !out.heat_enable);
    in.sensor_valid=true; hold(); assert(!out.heat_enable);
    reset_at(0); in.sensor_age_ms=201; advance(10); assert(out.fault==FAULT_SENSOR);
    reset_at(0); in.battery_age_ms=201; advance(10); assert(out.fault==FAULT_BATTERY);
    reset_at(0); hold(); in.temperature_dC=600; advance(10);
    assert(out.fault==FAULT_HOT && !out.heat_enable);
    reset_at(0); in.power_fault=true; advance(10); assert(out.fault==FAULT_POWER);
    reset_at(0); hold(); now+=101; out=controller_step(&c,now,in);
    assert(out.fault==FAULT_TIMING && !out.heat_enable);
    reset_at(0); c.cfg.max_run_ms=100; hold(); assert(out.fault==FAULT_TIMEOUT);
    reset_at(UINT32_MAX-2000u); hold(); assert(out.level==1 && out.heat_enable);
    reset_at(0); controller_init(&c,(Config){0});
    advance(10); assert(out.fault==FAULT_CONFIG && !out.heat_enable);
    reset_at(0); controller_init(&c,(Config){3000,3300,600,3600000,true});
    in.key_down=true; advance(4000); assert(!out.heat_enable);
    in.key_down=false; advance(100); hold(); assert(out.heat_enable);
    puts("PASS: button, levels, thermostat, LEDs, charging, undervoltage, faults, wraparound");
}
