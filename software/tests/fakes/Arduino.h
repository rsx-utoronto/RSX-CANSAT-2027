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
