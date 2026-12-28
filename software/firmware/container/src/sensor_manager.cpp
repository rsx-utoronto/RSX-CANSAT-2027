#include "sensor_manager.hpp"

#include <Arduino.h>
#include <Preferences.h>
#include <Wire.h>
#include <math.h>

using namespace FirmwareConfig;

namespace {

// NVS location of the saved launch-pad reference pressure.
constexpr const char* kSensorNamespace = "sensors";
constexpr const char* kNvsGroundKey = "ground_pa";

constexpr const char* kFlightNamespace = "flight";
constexpr const char* kFlightKey       = "record";

// Stored next to the record. Bump it whenever FlightRecord changes layout,
// so an old blob from a previous firmware is discarded instead of being
// misread.
constexpr uint8_t kRecordVersion = 1;

struct StoredBlob {
  uint8_t      version;
  FlightRecord record;
};

// Plausible pressure range in Pa, from about 9 km altitude up to a very high
// sea-level pressure. Anything outside this is a bad reading or a bad SIMP
// value and is ignored.
// **CHECK:** confirm the competition's simulation pressure profile stays
// inside this range, or valid SIMP values will be silently dropped.
constexpr float kMinValidPa = 30000.0f;
constexpr float kMaxValidPa = 110000.0f;

bool isValidPressure(float pa) {
  return pa >= kMinValidPa && pa <= kMaxValidPa;
}

}  // namespace

bool SensorManager::begin() {
  // **CHECK:** both release switches are assumed to close to ground.
  if (kReleaseDeployedSensorPin >= 0) pinMode(kReleaseDeployedSensorPin, INPUT_PULLUP);
  if (kPqClearedSensorPin >= 0) pinMode(kPqClearedSensorPin, INPUT_PULLUP);

  Wire.begin(kI2cSdaPin, kI2cSclPin, kI2cClockHz);

  // Each sensor is tried on its own, so one failure doesn't stop the other.
  const bool baro_up = baro_.begin(kBaroAddrPrimary, Wire) ||
                       baro_.begin(kBaroAddrSecondary, Wire);
  const bool power_up = power_.begin(kPowerMonitorAddr, kShuntOhms, Wire);

  // Restore the launch-pad reference from an earlier boot, if one was saved.
  // Without this, a reset mid-flight would measure altitude from sea level.
  Preferences prefs;
  if (prefs.begin(kSensorNamespace, /*readOnly=*/true)) {
    const float saved = prefs.getFloat(kNvsGroundKey, NAN);
    prefs.end();
    if (isValidPressure(saved)) {
      ground_pa_ = saved;
      ground_calibrated_ = true;
    }
  }

  baro_ok_ = baro_up;
  power_ok_ = power_up;
  return baro_up && power_up;
}

void SensorManager::update(uint32_t now_ms, bool sim_on) {
  // Unsigned subtraction handles millis() wrapping around.
  if (now_ms - last_sample_ms_ < kSensorPeriodMs) return;
  last_sample_ms_ = now_ms;

  // --- Power monitor -------------------------------------------------------
  if (power_.update()) {
    battery_v_ = power_.get_busVoltageV();
    const float ma = power_.get_currentA() * 1000.0f;
    // The packet field is unsigned. Negative current only happens through
    // noise near 0 or a wiring fault, so report it as 0.
    battery_ma_ = ma <= 0.0f ? 0 : (ma >= 65535.0f ? 65535 : static_cast<uint16_t>(ma));
  }
  power_ok_ = power_.get_health();

  // --- Barometer -----------------------------------------------------------
  // Temperature always comes from the real sensor, even in simulation.
  const bool baro_read = baro_.update();
  baro_ok_ = baro_.get_health();
  if (baro_read) temperature_c_ = baro_.get_temperatureC();

  // --- Altitude source -----------------------------------------------------
  if (sim_on) {
    // Use each SIMP value once. If the ground station stops sending, the
    // altitude holds instead of reusing a stale value as new samples.
    if (!sim_fresh_) return;
    sim_fresh_ = false;
    pressure_pa_ = sim_pa_;
    pushAltitude(pressureToAltitude(static_cast<float>(sim_pa_)), now_ms);
    return;
  }

  if (!baro_read) return;
  const float pa = baro_.get_pressurePa();
  if (!isValidPressure(pa)) return;
  pressure_pa_ = static_cast<uint32_t>(lroundf(pa));
  pushAltitude(pressureToAltitude(pa), now_ms);
}

void SensorManager::activateRelease() {
  // **CHECK:** actuator pending mechanical design. Account for MEC retries
  // and reset recovery. A heat-based actuator needs a bounded on-time.
}

bool SensorManager::isMechanismDeployed() const {
  return kReleaseDeployedSensorPin >= 0 && digitalRead(kReleaseDeployedSensorPin) == LOW;
}

bool SensorManager::isPqCleared() const {
  return kPqClearedSensorPin >= 0 && digitalRead(kPqClearedSensorPin) == LOW;
}

bool SensorManager::calibrateGroundLevel(bool sim_on) {
  // Calibrate from the newest unfiltered pressure. The filtered altitude is
  // relative to the old reference, so it can't be used here.
  float pa = NAN;
  if (sim_on) {
    pa = static_cast<float>(sim_pa_);
  } else if (baro_.update()) {
    pa = baro_.get_pressurePa();
  }
  if (!isValidPressure(pa)) return false;

  ground_pa_ = pa;
  ground_calibrated_ = true;
  saveGroundReference();

  // Earlier samples were measured against the old reference, so drop them.
  resetAltitudeFilter();
  return true;
}

void SensorManager::setSimulatedPressure(uint32_t pa) {
  if (!isValidPressure(static_cast<float>(pa))) return;  // Ignore bad SIMP values.
  sim_pa_ = pa;
  sim_fresh_ = true;
}

void SensorManager::resetAltitudeFilter() {
  for (float& v : alt_window_) v = 0.0f;
  alt_sum_ = 0.0f;
  alt_idx_ = 0;
  alt_count_ = 0;
  have_prev_alt_ = false;
  altitude_m_ = 0.0f;
  flight_.max_altitude_m = 0.0f;
  vertical_speed_mps_ = 0.0f;
}

float SensorManager::pressureToAltitude(float pa) const {
  // International barometric formula, with the launch-pad pressure as the
  // reference instead of sea level, so 0 m is the pad. Accurate to within
  // a few metres over the altitudes a CanSat reaches.
  return 44330.0f * (1.0f - powf(pa / ground_pa_, 1.0f / 5.255f));
}

void SensorManager::pushAltitude(float raw_alt_m, uint32_t now_ms) {
  // Moving average: replace the oldest sample and keep the running sum
  // updated. Until the window fills, average only the samples we have.
  if (alt_count_ == kAltitudeWindow) {
    alt_sum_ -= alt_window_[alt_idx_];
  } else {
    ++alt_count_;
  }
  alt_window_[alt_idx_] = raw_alt_m;
  alt_sum_ += raw_alt_m;
  alt_idx_ = static_cast<uint8_t>((alt_idx_ + 1) % kAltitudeWindow);

  const float alt = alt_sum_ / alt_count_;
  altitude_m_ = alt;
  sample_time_ms_ = now_ms;
  if (alt > flight_.max_altitude_m) flight_.max_altitude_m = alt;

  // Vertical speed: change in filtered altitude over time, then smoothed
  // with an exponential moving average, because differentiating amplifies
  // noise.
  if (have_prev_alt_) {
    const uint32_t dt_ms = now_ms - prev_alt_ms_;
    if (dt_ms > 0) {
      const float v = (alt - prev_alt_m_) * 1000.0f / static_cast<float>(dt_ms);
      vertical_speed_mps_ += kVerticalSpeedAlpha * (v - vertical_speed_mps_);
    }
  }
  prev_alt_m_ = alt;
  prev_alt_ms_ = now_ms;
  have_prev_alt_ = true;
}

void SensorManager::saveGroundReference() {
  // Writes only on CAL, a few times per mission, so flash wear is not a
  // concern.
  Preferences prefs;
  if (prefs.begin(kSensorNamespace, /*readOnly=*/false)) {
    prefs.putFloat(kNvsGroundKey, ground_pa_);
    prefs.end();
  }
}

void SensorManager::resetFlight(uint32_t now_ms) {
  flight_ = FlightRecord{};
  base_ms_ = 0;
  epoch_ms_ = now_ms;
  last_save_ms_ = now_ms;
  resetAltitudeFilter();
}

bool SensorManager::loadFlightRecord(uint32_t now_ms) {
  resetFlight(now_ms);
  Preferences prefs;
  if (!prefs.begin(kFlightNamespace, /*readOnly=*/true)) return false;
  StoredBlob blob{};
  const size_t got = prefs.getBytes(kFlightKey, &blob, sizeof(blob));
  prefs.end();
  if (got != sizeof(blob) || blob.version != kRecordVersion) return false;

  flight_ = blob.record;
  // Continue mission time from the last save; time between that save and
  // the reset is lost until a persistent clock is fitted.
  base_ms_ = flight_.mission_time_ms;
  // Packets sent after the last save aren't on record, so skip ahead
  // rather than risk sending a packet number twice.
  flight_.packet_count += kPacketCountResetMargin;
  return true;
}

uint32_t SensorManager::missionTimeMs(uint32_t now_ms) const {
  return base_ms_ + (now_ms - epoch_ms_);
}

bool SensorManager::utcSecondsOfDay(uint32_t now_ms, uint32_t& out) const {
  if (!flight_.utc_set) return false;
  const uint32_t elapsed_s = (missionTimeMs(now_ms) - flight_.mission_ms_at_utc_set) / 1000u;
  out = (flight_.utc_seconds_at_set + elapsed_s) % 86400u;
  return true;
}

void SensorManager::setUtc(uint32_t now_ms, uint32_t seconds_of_day) {
  flight_.utc_set = true;
  flight_.utc_seconds_at_set = seconds_of_day;
  flight_.mission_ms_at_utc_set = missionTimeMs(now_ms);
}

void SensorManager::saveFlight(uint32_t now_ms, const MissionManager& mission, bool force) {
  const bool changed = flight_.state != mission.getFlState() ||
                       flight_.landed != mission.isLanded() ||
                       flight_.mech_state != mission.mechState();
  if (!force && !changed && now_ms - last_save_ms_ < kPersistPeriodMs) return;

  flight_.state = mission.getFlState();
  flight_.landed = mission.isLanded();
  flight_.mech_state = mission.mechState();
  flight_.mission_time_ms = missionTimeMs(now_ms);
  const StoredBlob blob{kRecordVersion, flight_};
  Preferences prefs;
  if (prefs.begin(kFlightNamespace, /*readOnly=*/false)) {
    prefs.putBytes(kFlightKey, &blob, sizeof(blob));
    prefs.end();
  }
  last_save_ms_ = now_ms;
}
