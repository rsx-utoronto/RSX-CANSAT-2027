#include "mission_manager.hpp"

#include <math.h>
#include <string.h>

#include "config.hpp"

using namespace FirmwareConfig;

void MissionManager::setFlState(FlightState state) {
    fl_state = state;
    confirm_count = 0;  // Start confirming the next transition from scratch.
}

bool MissionManager::arm() {
    if (fl_state != IDLE) return false;
    setFlState(LAUNCH_PAD);
    return true;
}

SimCommandResult MissionManager::simCommand(const char* arg) {
    if (arg == nullptr) return SimCommandResult::Rejected;

    if (strcmp(arg, "ENABLE") == 0) {
        // ENABLE only arms simulation; it doesn't start it.
        if (sim_status == SIM_OFF) sim_status = SIM_EN;
        return SimCommandResult::Enabled;
    }
    if (strcmp(arg, "ACTIVATE") == 0) {
        if (sim_status == SIM_OFF) return SimCommandResult::Rejected;  // Needs ENABLE first.
        sim_status = SIM_ON;
        op_mode = OPMODE_SIM;
        return SimCommandResult::Activated;
    }
    if (strcmp(arg, "DISABLE") == 0) {
        sim_status = SIM_OFF;
        op_mode = OPMODE_FLIGHT;
        return SimCommandResult::Disabled;
    }
    return SimCommandResult::Rejected;
}

void MissionManager::restore(FlightState state, bool was_landed, uint8_t saved_mech_state) {
    setFlState(state);
    landed = was_landed;
    mech_state = saved_mech_state;
    release_pending = (mech_state & kActivated) != 0;  // Re-assert the output after reboot.
    release_time_known = false;
    sim_status = SIM_OFF;
    op_mode = OPMODE_FLIGHT;
}

bool MissionManager::takeReleaseRequest() {
    if (!release_pending) return false;
    release_pending = false;
    mech_state |= kActivated;
    return true;
}

void MissionManager::confirmPqClearance(uint32_t now_ms) {
    // Latch the first clearance. Switch bounce and MEC retries must never
    // restart the five-second telemetry countdown (CTR16).
    if ((mech_state & kActivated) == 0 || pqReleased()) return;
    mech_state |= kCleared;
    release_ms = now_ms;
    release_time_known = true;
}

uint32_t MissionManager::msSinceRelease(uint32_t now_ms) const {
    // A saved clearance has no timestamp from the current boot.
    return release_time_known ? now_ms - release_ms : UINT32_MAX;
}

FlightState MissionManager::updateState(float altitude_m, float max_altitude_m,
                                         float vertical_speed_mps, uint32_t sample_time_ms) {
    // Only count each altitude sample once. The main loop can run many times
    // between barometer samples (or SIMP packets in simulation mode).
    if (have_sample && sample_time_ms == last_sample_ms) return fl_state;
    have_sample = true;
    last_sample_ms = sample_time_ms;

    // Work out whether the condition for leaving the current state holds,
    // and which state it leads to.
    bool condition = false;
    FlightState next = fl_state;

    switch (fl_state) {
        case LAUNCH_PAD:
            condition = altitude_m > kLaunchAltitudeM &&
                        vertical_speed_mps > kLaunchSpeedMps;
            next = ASCENT;
            break;

        case ASCENT:
            // Apogee is detected once altitude has clearly dropped below the
            // peak, not when the speed first reaches zero, which noise can
            // briefly cause during the climb.
            condition = max_altitude_m - altitude_m > kApogeeDropM;
            next = APOGEE;
            break;

        case APOGEE:
            // C3: release at 90 % of peak altitude on the way down.
            condition = altitude_m <= kReleaseFraction * max_altitude_m;
            next = PQ_RELEASE;
            break;

        case PQ_RELEASE:
            // Landing: vertical speed near zero for kLandedConfirmMs.
            if (!landed) {
                if (fabsf(vertical_speed_mps) < kLandedSpeedMps) {
                    if (!still_tracking) {
                        still_tracking = true;
                        still_since_ms = sample_time_ms;
                    } else if (sample_time_ms - still_since_ms >= kLandedConfirmMs) {
                        landed = true;
                    }
                } else {
                    still_tracking = false;
                }
            }
            return fl_state;

        case IDLE:
            // Not armed: no automatic transitions.
            return fl_state;
    }

    // Debounce: the condition must hold for several new samples in a row.
    if (!condition) {
        confirm_count = 0;
        return fl_state;
    }
    if (++confirm_count >= kStateConfirmSamples) {
        setFlState(next);
        if (next == PQ_RELEASE) requestRelease();
    }
    return fl_state;
}
