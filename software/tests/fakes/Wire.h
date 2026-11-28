#pragma once

// Fake I2C bus for PC tests. Does nothing: the fake drivers don't use it.

#include <stdint.h>

class TwoWire {
public:
  bool begin(int sda_pin, int scl_pin, uint32_t clock_hz) {
    (void)sda_pin;
    (void)scl_pin;
    (void)clock_hz;
    return true;
  }
};

inline TwoWire Wire;
