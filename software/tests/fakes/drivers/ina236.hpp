#pragma once

// Fake INA236 driver for PC tests. Same interface as
// software/firmware_lib/inc/drivers/ina236.hpp; the values come from
// g_fake_power, which the test sets.

#include <stdint.h>

#include <Wire.h>

struct FakePower {
  bool  present   = true;   // begin() succeeds
  bool  read_ok   = true;   // update() succeeds
  float bus_v     = 7.40f;
  float current_a = 0.120f; // signed, like the real chip
};
inline FakePower g_fake_power;

class Ina236 {
public:
  bool begin(uint8_t addr, float shunt_ohms, TwoWire& bus = Wire) {
    (void)addr;
    (void)shunt_ohms;
    (void)bus;
    ok_ = g_fake_power.present;
    return ok_;
  }

  bool update() {
    if (!ok_ || !g_fake_power.read_ok) {
      ++fail_total_;
      if (fail_streak_ < 255) ++fail_streak_;
      return false;
    }
    fail_streak_ = 0;
    bus_v_ = g_fake_power.bus_v;
    current_a_ = g_fake_power.current_a;
    return true;
  }

  float    get_busVoltageV() const { return bus_v_; }
  float    get_currentA()    const { return current_a_; }
  bool     get_health()      const { return ok_ && fail_streak_ < 5; }
  uint32_t readFailures()    const { return fail_total_; }

private:
  float    bus_v_       = 0.0f;
  float    current_a_   = 0.0f;
  bool     ok_          = false;
  uint8_t  fail_streak_ = 0;
  uint32_t fail_total_  = 0;
};
