#pragma once

// Fake Arduino core for PC tests. See README.md in this folder.
// Only what the flight sources under test actually use.

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

// The clock. Tests set or advance it; flight code reads it through millis().
inline uint32_t g_fake_millis = 0;

inline uint32_t millis() { return g_fake_millis; }

// Active-low release switches default to open (pulled high).
constexpr int LOW = 0;
constexpr int HIGH = 1;
constexpr int INPUT_PULLUP = 0x05;
inline bool g_fake_switch_closed[40] = {};
inline void pinMode(int, int) {}
inline int digitalRead(int pin) { return g_fake_switch_closed[pin] ? LOW : HIGH; }
