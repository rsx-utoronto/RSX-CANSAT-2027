#pragma once

// SensorManager owns the container hardware, calibration and flight recovery.
// MissionManager decides when to release and tracks the result.
// **CHECK:** verify sensor readings and release switches on the bench.

#include <stdint.h>

#include "config.hpp"
#include "drivers/bmp581.hpp"
#include "drivers/ina236.hpp"
#include "mission_manager.hpp"

// Version 1 of the NVS flight record. Preserve field order and types.
struct FlightRecord {
  FlightState state          = IDLE;
  bool        landed         = false;
  uint8_t     mech_state     = 0;      // MECH_STATE: bit 0 activated, bit 1 cleared.
  uint32_t    packet_count   = 0;
  uint32_t    command_count  = 0;
  uint32_t    mission_time_ms = 0;     // Mission time at the last save.
  float       max_altitude_m = 0.0f;   // Needed for the 90 % release after a reset.
  // UTC from the ST command (F3): the UTC time of day and the mission time
  // at which it was set. UTC "now" is derived from the mission clock.
  bool        utc_set        = false;
  uint32_t    utc_seconds_at_set = 0;
  uint32_t    mission_ms_at_utc_set = 0;
};

class SensorManager {
public:
  // Starts the I2C bus, initialises both sensors and loads the saved
  // launch-pad reference from flash. Returns true only if every sensor came
  // up; the manager still works with whatever did, so the caller may continue.
  bool begin();

  // Call every loop. Samples sensors at most every kSensorPeriodMs and
  // updates the filtered values.
  //   now_ms : current millis()
  //   sim_on : true while simulation mode is active (SIM_ON). Altitude then
  //            comes from setSimulatedPressure() instead of the barometer.
  void update(uint32_t now_ms, bool sim_on);

  // Release hardware (CTR10–12). Read the switches independently of the
  // slower barometer sampling period.
  void activateRelease();
  bool isMechanismDeployed() const;
  bool isPqCleared() const;

  // Latest values. Units are in the names. main.cpp reads these and passes
  // what MissionManager needs to updateState() as plain numbers, so
  // MissionManager doesn't include this Arduino-dependent header.
  float    get_altitudeM() const        { return altitude_m_; }          // smoothed, above the pad
  float    get_maxAltitudeM() const     { return flight_.max_altitude_m; }
  float    get_verticalSpeedMps() const { return vertical_speed_mps_; }  // positive when climbing
  uint32_t get_pressurePa() const       { return pressure_pa_; }         // real or simulated
  float    get_temperatureC() const     { return temperature_c_; }       // barometer die
  float    get_batteryV() const         { return battery_v_; }
  uint16_t get_batteryMa() const        { return battery_ma_; }
  bool     get_baroHealth() const       { return baro_ok_; }
  bool     get_powerHealth() const      { return power_ok_; }
  uint32_t get_sampleTimeMs() const     { return sample_time_ms_; }      // millis() of the last altitude sample

  // CAL command: makes the current pressure the zero-altitude reference and
  // saves it to flash. Uses the simulated pressure if sim_on is true.
  // Returns false if there is no valid pressure to calibrate with.
  // **CHECK:** CAL during simulation overwrites the saved launch-pad
  // reference with a simulated pressure. Run CAL again after leaving
  // simulation, or decide to block CAL while sim_on is true.
  bool calibrateGroundLevel(bool sim_on);

  // Launch-pad reference pressure in Pa, and whether one has been set (by
  // CAL now or in an earlier boot).
  float groundReferencePa() const { return ground_pa_; }
  bool  isGroundCalibrated() const { return ground_calibrated_; }

  // SIMP command: the next simulated pressure in Pa. Each value becomes one
  // altitude sample on the next update().
  void setSimulatedPressure(uint32_t pa);

  // Clears the altitude filter and max altitude. Call when entering or
  // leaving simulation mode, so real and simulated samples are never
  // averaged together.
  void resetAltitudeFilter();

  // Flight recovery (F1, F2, F8). Load once at boot. Save after commands,
  // state changes and periodically during flight. RST retains pad calibration.
  bool loadFlightRecord(uint32_t now_ms);
  void resetFlight(uint32_t now_ms);
  void saveFlight(uint32_t now_ms, const MissionManager& mission, bool force = false);
  const FlightRecord& flightRecord() const { return flight_; }
  void countCommand() { ++flight_.command_count; }
  uint32_t nextPacketCount() { return ++flight_.packet_count; }

  uint32_t missionTimeMs(uint32_t now_ms) const;
  bool utcSecondsOfDay(uint32_t now_ms, uint32_t& out) const;
  void setUtc(uint32_t now_ms, uint32_t seconds_of_day);

private:
  FlightRecord flight_;
  uint32_t base_ms_ = 0;   // Mission time at the last boot or RST.
  uint32_t epoch_ms_ = 0;  // Corresponding millis() value.
  uint32_t last_save_ms_ = 0;

  // Altitude in metres of pressure pa above the launch-pad reference.
  float pressureToAltitude(float pa) const;

  // Feeds one raw altitude sample through the moving-average filter and
  // updates max altitude and vertical speed.
  void pushAltitude(float raw_alt_m, uint32_t now_ms);

  // Saves ground_pa_ to flash.
  void saveGroundReference();

  Bmp581 baro_;
  Ina236 power_;

  // Latest values, returned by the getters above.
  float    altitude_m_         = 0.0f;  // Smoothed, metres above the launch pad.
  float    vertical_speed_mps_ = 0.0f;  // Positive when climbing.
  uint32_t pressure_pa_        = 0;     // Real or simulated, whichever is in use.
  float    temperature_c_      = 0.0f;  // Barometer die temperature.
  float    battery_v_          = 0.0f;
  uint16_t battery_ma_         = 0;     // Clamped to 0 if current reads negative.
  bool     baro_ok_            = false; // Barometer answering and reading.
  bool     power_ok_           = false; // INA236 answering and reading.
  uint32_t sample_time_ms_     = 0;     // millis() of the last altitude sample.

  float ground_pa_         = 101325.0f;  // Standard sea level until calibrated.
  bool  ground_calibrated_ = false;

  uint32_t sim_pa_    = 0;
  bool     sim_fresh_ = false;  // A SIMP value is waiting to be used.

  uint32_t last_sample_ms_ = 0;

  // Moving-average ring buffer. alt_sum_ is kept up to date so each sample
  // costs O(1).
  float   alt_window_[FirmwareConfig::kAltitudeWindow] = {};
  float   alt_sum_    = 0.0f;
  uint8_t alt_idx_    = 0;
  uint8_t alt_count_  = 0;

  // Previous filtered altitude and its time, used for vertical speed.
  float    prev_alt_m_    = 0.0f;
  uint32_t prev_alt_ms_   = 0;
  bool     have_prev_alt_ = false;
};
