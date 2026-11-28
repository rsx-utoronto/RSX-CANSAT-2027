#pragma once

// Fake BMP581 driver for PC tests. Same interface as
// software/firmware_lib/inc/drivers/bmp581.hpp; the values come from
// g_fake_baro, which the test sets.

#include <stdint.h>

#include <Wire.h>

struct FakeBaro {
  bool  present       = true;      // begin() succeeds
  bool  read_ok       = true;      // update() succeeds
  float pressure_pa   = 101325.0f;
  float temperature_c = 20.0f;
};
inline FakeBaro g_fake_baro;

class Bmp581 {
public:
  bool begin(uint8_t addr = 0x47, TwoWire& bus = Wire) {
    (void)addr;
    (void)bus;
    ok_ = g_fake_baro.present;
    return ok_;
  }

  bool update() {
    if (!ok_ || !g_fake_baro.read_ok) {
      ++fail_total_;
      if (fail_streak_ < 255) ++fail_streak_;
      return false;
    }
    fail_streak_ = 0;
    pressure_pa_ = g_fake_baro.pressure_pa;
    temp_c_ = g_fake_baro.temperature_c;
    return true;
  }

  float get_pressurePa()   const { return pressure_pa_; }
  float get_temperatureC() const { return temp_c_; }
  bool  get_health()       const { return ok_ && fail_streak_ < 5; }
  uint32_t readFailures()  const { return fail_total_; }

private:
  float    pressure_pa_ = 0.0f;
  float    temp_c_      = 0.0f;
  bool     ok_          = false;
  uint8_t  fail_streak_ = 0;
  uint32_t fail_total_  = 0;
};
