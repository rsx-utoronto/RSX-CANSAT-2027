#pragma once

#include <stddef.h>
#include <stdint.h>

#include "mission_manager.hpp"

// Container wire format. Each ESP-NOW packet carries one ASCII line without
// a terminator. The ground bridge appends CRLF for USB serial framing.
// Commands use CMD,<team>,<OP>[,<value>], e.g. CMD,1000,SIMP,101325.
// Trailing whitespace is accepted for direct USB commands too.

enum class CommandOp : uint8_t {
  Unknown,  // Well-formed, our team, but an op we don't support.
  CX,
  ST,
  SIM,
  SIMP,
  CAL,
  ARM,
  MEC,
  RST
};

enum class ParseResult : uint8_t {
  Ok,           // out is filled in (op may still be Unknown).
  NotACommand,  // Doesn't start with "CMD,".
  WrongTeam,    // Addressed to another team: ignore silently.
  Malformed     // Missing fields, bad team number, or too long.
};

struct ParsedCommand {
  CommandOp op = CommandOp::Unknown;
  char op_text[8] = "";   // The op exactly as received, e.g. "SIMP".
  char value[40]  = "";   // Everything after the op's comma, may be empty.
};

// Parses one command line. text does not need to be NUL-terminated.
ParseResult parseCommand(const char* text, size_t len, uint16_t team_id,
                         ParsedCommand& out);

// Builds the CMD_ECHO telemetry text: op and value joined with nothing in
// between and with commas removed, because a comma would add a CSV column.
// e.g. ("CX", "ON") -> "CXON", ("SIMP", "101325") -> "SIMP101325".
void buildCommandEcho(const ParsedCommand& cmd, char* out, size_t size);

// Parses a whole decimal number with no sign or junk, e.g. a SIMP value.
bool parseUint32(const char* text, uint32_t& out);

// Parses "hh:mm:ss" (24 h) into seconds since midnight.
bool parseTimeOfDay(const char* text, uint32_t& seconds_out);

// Container CSV in the guide's column order. MISSION_TIME is in seconds
// with three decimals. MECH_STATE is hex (bit 0 activated, bit 1 cleared).
// ID,MISSION_TIME,PACKET_COUNT,COMMAND_COUNT,MODE,ALTITUDE,PRESSURE,
// TEMPERATURE,BATT_V,BATT_I,MECH_STATE,STATE,CMD_ECHO
// 1000C,12.345,42,3,F,123.4,101325,23.5,7.42,123,03,ASCENT,CAL
struct TelemetryFrame {
  uint16_t      team_id            = 0;
  uint32_t      mission_time_ms    = 0;
  uint32_t      packet_count       = 0;
  uint32_t      command_count      = 0;
  OperatingMode mode               = OPMODE_FLIGHT;
  float         altitude_m         = 0.0f;
  uint32_t      pressure_pa        = 0;
  float         temperature_c      = 0.0f;
  float         battery_v          = 0.0f;
  uint16_t      battery_ma         = 0;
  uint8_t       mech_state         = 0;
  FlightState   state              = IDLE;
  const char*   cmd_echo           = "";
};

// Writes the CSV line (no terminator) into buf. Returns the number of
// characters written, or 0 if buf is too small (nothing should be sent).
size_t formatTelemetry(const TelemetryFrame& frame, char* buf, size_t size);

// How often to send telemetry right now (CTR15, CTR16):
//   * 4 Hz (kTelemetryFastPeriodMs) from power-on,
//   * 1 Hz (kTelemetrySlowPeriodMs) from 5 s after the PQ release,
//   * never again once landing is detected.
// Returns the period in ms, or 0 for "don't transmit".
//   released          : the PQ release has happened
//   ms_since_release  : time since release; pass UINT32_MAX if the release
//                       time is unknown (e.g. after a reset), which selects 1 Hz
//   landed            : landing detected
//   enabled           : telemetry switched on (CX ON/OFF command)
uint32_t telemetryPeriodMs(bool released, uint32_t ms_since_release,
                           bool landed, bool enabled);
