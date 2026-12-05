// State machine driver: runs the container's REAL MissionManager
// (software/firmware/container/src/mission_manager.cpp) on a PC, controlled
// by text commands on stdin. state_machine_test.py compiles and drives it;
// you normally don't run this directly.
//
// Commands (one per line, case-sensitive; blank lines and "#..." ignored):
//
//   ARM                         ARM command: IDLE -> LAUNCH_PAD
//   SIM ENABLE|ACTIVATE|DISABLE SIM command (F6)
//   RESTORE <STATE> <0|1>       as after a reset: state name, landed flag
//   A <t_ms> <alt_m>            one altitude sample. The driver works out max
//                               altitude and vertical speed itself, the simple
//                               way (running max, d(alt)/dt, no filtering)
//   R <t_ms> <alt_m> <max_m> <speed_mps>
//                               one raw sample: you give every value, for
//                               edge cases the simple way can't produce
//
// Output (one line per input that does something):
//
//   OK <command> <1|0>          result of ARM / SIM / RESTORE (1 = accepted)
//   ROW <t_ms> <alt> <max> <speed> <STATE> <landed>    after every sample
//   STATE <FROM> <TO> <t_ms> <alt> <max>               on every state change
//   LANDED <t_ms> <alt>                                when landing is detected
//   ERROR <message>                                    bad input line
//
// Only MissionManager is under test here: no pressure, no sensor filter. For
// the whole chain (pressure -> SensorManager filter -> MissionManager) use
// replay_mission.py instead.

#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "mission_manager.hpp"

namespace {

bool parseState(const char* name, FlightState& out) {
  const FlightState all[] = {IDLE, LAUNCH_PAD, ASCENT, APOGEE, PQ_RELEASE};
  for (FlightState s : all) {
    if (strcmp(name, flight_state_to_string(s)) == 0) {
      out = s;
      return true;
    }
  }
  return false;
}

}  // namespace

int main() {
  MissionManager mission;

  // For "A" samples: running max and the previous sample for the speed.
  float max_alt = 0.0f;
  bool have_prev = false;
  float prev_alt = 0.0f;
  unsigned long prev_t = 0;

  char line[256];
  while (fgets(line, sizeof(line), stdin)) {
    char cmd[16] = "";
    if (sscanf(line, "%15s", cmd) != 1 || cmd[0] == '#') continue;

    if (strcmp(cmd, "ARM") == 0) {
      printf("OK ARM %d\n", mission.arm() ? 1 : 0);

    } else if (strcmp(cmd, "SIM") == 0) {
      char arg[16] = "";
      sscanf(line, "%*s %15s", arg);
      const bool ok = mission.simCommand(arg) != SimCommandResult::Rejected;
      printf("OK SIM_%s %d\n", arg, ok ? 1 : 0);

    } else if (strcmp(cmd, "RESTORE") == 0) {
      char name[16] = "";
      int landed = 0;
      FlightState s;
      if (sscanf(line, "%*s %15s %d", name, &landed) != 2 || !parseState(name, s)) {
        printf("ERROR bad RESTORE line: %s", line);
        continue;
      }
      mission.restore(s, landed != 0);
      printf("OK RESTORE 1\n");

    } else if (strcmp(cmd, "A") == 0 || strcmp(cmd, "R") == 0) {
      unsigned long t = 0;
      float alt = 0.0f, max = 0.0f, speed = 0.0f;
      if (cmd[0] == 'A') {
        if (sscanf(line, "%*s %lu %f", &t, &alt) != 2) {
          printf("ERROR bad A line: %s", line);
          continue;
        }
        if (alt > max_alt) max_alt = alt;
        max = max_alt;
        if (have_prev && t > prev_t) speed = (alt - prev_alt) * 1000.0f / static_cast<float>(t - prev_t);
        have_prev = true;
        prev_alt = alt;
        prev_t = t;
      } else if (sscanf(line, "%*s %lu %f %f %f", &t, &alt, &max, &speed) != 4) {
        printf("ERROR bad R line: %s", line);
        continue;
      }

      const FlightState before = mission.getFlState();
      const bool landed_before = mission.isLanded();
      const FlightState after =
          mission.updateState(alt, max, speed, static_cast<uint32_t>(t));
      if (after != before) {
        printf("STATE %s %s %lu %.2f %.2f\n", flight_state_to_string(before),
               flight_state_to_string(after), t, static_cast<double>(alt),
               static_cast<double>(max));
      }
      if (mission.isLanded() && !landed_before) {
        printf("LANDED %lu %.2f\n", t, static_cast<double>(alt));
      }
      printf("ROW %lu %.2f %.2f %.2f %s %d\n", t, static_cast<double>(alt),
             static_cast<double>(max), static_cast<double>(speed),
             flight_state_to_string(after), mission.isLanded() ? 1 : 0);

    } else {
      printf("ERROR unknown command: %s", line);
    }
  }
  return 0;
}
