# Test fakes

Stand-ins for Arduino and hardware headers, so real flight sources
(e.g. `container/src/sensor_manager.cpp`) compile **unchanged** on a PC.

A test puts this folder **first** on the include path:

    c++ -Isoftware/tests/fakes -Isoftware/firmware/container/include \
        -Isoftware/firmware_lib/inc ...

so `#include <Arduino.h>` or `#include "drivers/bmp581.hpp"` finds the fake
here before the real one. Nothing in the flight build includes this folder.

| Fake | Replaces | What a test controls |
|---|---|---|
| `Arduino.h` | Arduino core | `g_fake_millis` (the clock) |
| `Wire.h` | I2C bus | nothing (does nothing) |
| `Preferences.h` | ESP32 NVS flash | in-memory store that survives a "reboot"; `fakeFlashWipe()` |
| `drivers/bmp581.hpp` | BMP581 barometer driver | `g_fake_baro`: present, read_ok, pressure, temperature |
| `drivers/ina236.hpp` | INA236 power monitor driver | `g_fake_power`: present, read_ok, volts, amps |

Keep each fake's functions identical in name and signature to the real
header. If a real driver gains a function that flight code calls, add it here
too, or the tests stop compiling (which is the point: they tell you).
