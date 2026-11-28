// Mission replay: runs a simulated-pressure flight through the container's
// REAL flight code on a PC.
//
//   pressures (stdin) -> SensorManager (real: pressure->altitude, moving
//   average, vertical speed) -> MissionManager (real: flight states)
//
// Arduino, I2C, flash and the sensor drivers are replaced by the fakes in
// software/tests/fakes, so sensor_manager.cpp and mission_manager.cpp compile
// unchanged. Use replay_mission.py rather than running this directly: it
// parses the profile file, compiles this program, and checks the output.
//
// The command sequence matches a simulation run (container_sim_flight.py and
// the judges' procedure): SIM ENABLE, SIM ACTIVATE, first SIMP, CAL, ARM,
// then one SIMP per second. Between SIMPs the loop runs every kLoopMs, like
// main.cpp's loop(), so each SIMP becomes exactly one altitude sample.
//
// Input : one pressure in Pa per line on stdin.
// Output: "#" event lines, then CSV rows, one per SIMP:
//   t_s,pressure_pa,altitude_m,max_altitude_m,vertical_speed_mps,state,landed

#include <Arduino.h>
#include <Preferences.h>  // fakeFlashWipe()

#include <stdio.h>
#include <stdlib.h>

#include <vector>

#include "mission_manager.hpp"
#include "sensor_manager.hpp"

namespace {

constexpr uint32_t kLoopMs = 10;      // main.cpp's loop() has no delay; 10 ms is plenty
constexpr uint32_t kSimpPeriodMs = 1000;  // ground station sends SIMP at 1 Hz (GS8, F4)

SensorManager  g_sensors;
MissionManager g_mission;

// One pass of main.cpp's loop() steps 2 and 3 (sensors, then flight state).
void loopOnce(uint32_t now) {
  g_sensors.update(now, g_mission.simActive());
  const FlightState before = g_mission.getFlState();
  const bool landed_before = g_mission.isLanded();
  const FlightState after = g_mission.updateState(
      g_sensors.get_altitudeM(), g_sensors.get_maxAltitudeM(),
      g_sensors.get_verticalSpeedMps(), g_sensors.get_sampleTimeMs());
  if (after != before) {
    printf("# STATE %s -> %s t=%.3f alt=%.2f max=%.2f\n", flight_state_to_string(before),
           flight_state_to_string(after), (now - 1000u) / 1000.0,
           static_cast<double>(g_sensors.get_altitudeM()),
           static_cast<double>(g_sensors.get_maxAltitudeM()));
  }
  if (g_mission.isLanded() && !landed_before) {
    printf("# LANDED t=%.3f alt=%.2f\n", (now - 1000u) / 1000.0,
           static_cast<double>(g_sensors.get_altitudeM()));
  }
}

// Runs the loop for one SIMP period.
void runFor(uint32_t ms) {
  for (uint32_t t = 0; t < ms; t += kLoopMs) {
    g_fake_millis += kLoopMs;
    loopOnce(g_fake_millis);
  }
}

}  // namespace

int main() {
  std::vector<uint32_t> pressures;
  char line[64];
  while (fgets(line, sizeof(line), stdin)) {
    char* end = nullptr;
    const unsigned long v = strtoul(line, &end, 10);
    if (end != line) pressures.push_back(static_cast<uint32_t>(v));
  }
  if (pressures.empty()) {
    printf("# ERROR no pressures on stdin\n");
    return 2;
  }

  fakeFlashWipe();
  g_fake_millis = 1000;  // t = 0 in the output
  if (!g_sensors.begin()) printf("# WARNING sensors did not start\n");

  // SIM ENABLE, SIM ACTIVATE. main.cpp resets the altitude filter when
  // simulation turns on, so real and simulated samples never mix.
  g_mission.simCommand("ENABLE");
  if (g_mission.simCommand("ACTIVATE") != SimCommandResult::Activated) {
    printf("# ERROR SIM ACTIVATE refused\n");
    return 2;
  }
  g_sensors.resetAltitudeFilter();

  // First SIMP, then CAL at that pressure (0 m = first sample), then ARM.
  g_sensors.setSimulatedPressure(pressures[0]);
  runFor(kSimpPeriodMs);
  if (!g_sensors.calibrateGroundLevel(true)) {
    printf("# ERROR CAL refused (first pressure %lu Pa invalid?)\n",
           static_cast<unsigned long>(pressures[0]));
    return 2;
  }
  if (!g_mission.arm()) {
    printf("# ERROR ARM refused\n");
    return 2;
  }
  g_fake_millis = 1000;  // the profile itself starts at t = 0

  printf("t_s,pressure_pa,altitude_m,max_altitude_m,vertical_speed_mps,state,landed\n");
  for (size_t i = 0; i < pressures.size(); ++i) {
    g_sensors.setSimulatedPressure(pressures[i]);
    runFor(kSimpPeriodMs);
    printf("%zu,%lu,%.2f,%.2f,%.2f,%s,%d\n", i + 1, static_cast<unsigned long>(pressures[i]),
           static_cast<double>(g_sensors.get_altitudeM()),
           static_cast<double>(g_sensors.get_maxAltitudeM()),
           static_cast<double>(g_sensors.get_verticalSpeedMps()),
           flight_state_to_string(g_mission.getFlState()), g_mission.isLanded() ? 1 : 0);
  }
  return 0;
}
