"""State machine tests in Python, driving the REAL mission_manager.cpp through
state_machine_driver.cpp (see state_machine_test.py). Never opens a port.

Each test builds a list of altitudes (or raw samples), runs it, and checks the
states. To add a test: copy one of the methods below and change the data and
the assertions. Write expected numbers from the guide (e.g. 0.9 for C3), not
from config.hpp, so a wrong setting fails the test.

Run from the repository root:
    python3 -m unittest discover -s software/tests -p 'test_state_machine.py' -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import state_machine_test as smt  # noqa: E402


def climb_and_descend(peak=700.0, climb_step=6.0, descent_step=1.0, pad=20, ground=60):
    """Simple flight at 10 Hz: pad, climb in climb_step m steps, descend in
    descent_step m steps (1 m per 0.1 s = 10 m/s), then sit on the ground."""
    alts = [0.0] * pad
    a = 0.0
    while a < peak:
        a = min(peak, a + climb_step)
        alts.append(a)
    while a > 0:
        a = max(0.0, a - descent_step)
        alts.append(a)
    return alts + [0.0] * ground


class StateMachineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="cansat-sm-tests-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.exe = smt.build(cls.temp.name)

    # --- whole flights ---------------------------------------------------

    def test_full_flight_states_and_release(self):
        alts = climb_and_descend(peak=700)
        r = smt.run_flight(self.exe, alts)
        self.assertEqual(smt.check_flight(r, alts), [])
        self.assertEqual(r.state_sequence(), ["LAUNCH_PAD", "ASCENT", "APOGEE", "PQ_RELEASE"])
        release = r.transition("PQ_RELEASE")
        self.assertLessEqual(release["alt"], 0.9 * 700)        # C3
        self.assertGreaterEqual(release["alt"], 0.9 * 700 - 5)  # not far below
        self.assertTrue(r.landed)

    def test_example_altitude_file(self):
        alts, times = smt.load_altitude_file(HERE / "altitude_profiles/example_flight.txt")
        r = smt.run_flight(self.exe, alts, times_s=times)
        self.assertEqual(smt.check_flight(r, alts), [])

    def test_low_flight_still_releases_at_90_percent(self):
        alts = climb_and_descend(peak=150)
        r = smt.run_flight(self.exe, alts)
        self.assertEqual(smt.check_flight(r, alts), [])

    # --- before launch -----------------------------------------------------

    def test_nothing_happens_without_arm(self):
        r = smt.run_flight(self.exe, climb_and_descend(), arm=False)
        self.assertEqual(r.transitions, [])
        self.assertEqual(r.final_state, "IDLE")

    def test_single_spike_on_pad_does_not_launch(self):
        alts = [0.0] * 20 + [100.0] + [0.0] * 20
        r = smt.run_flight(self.exe, alts)
        self.assertEqual(r.final_state, "LAUNCH_PAD")

    def test_launch_needs_height_and_climb_rate(self):
        # Raw samples ("R t alt max speed"), so height and speed are set
        # independently. Above 20 m but not climbing, then climbing but low.
        lines = ["ARM"]
        t = 1000
        for _ in range(10):
            t += 100
            lines.append(f"R {t} 50 50 0")      # high, still
        for _ in range(10):
            t += 100
            lines.append(f"R {t} 10 50 30")     # fast, low
        r = smt.run_commands(self.exe, lines)
        self.assertEqual(r.final_state, "LAUNCH_PAD")

    # --- in flight ----------------------------------------------------------

    def test_states_never_go_backwards(self):
        # Climb, apogee, then a gust lifts the CanSat 20 m back up.
        alts = climb_and_descend(peak=700)
        apogee_i = alts.index(700.0)
        gust = alts[: apogee_i + 30] + [alts[apogee_i + 30] + 20] * 10 + alts[apogee_i + 30:]
        r = smt.run_flight(self.exe, gust)
        order = smt.FLIGHT_ORDER
        seq = r.state_sequence()
        self.assertEqual(seq, sorted(seq, key=order.index))

    def test_release_after_reset_uses_saved_peak(self):
        # Reset during descent: restored to APOGEE, peak 700 m from the flight
        # record. Release must still happen at <= 630 m.
        lines = ["RESTORE APOGEE 0"]
        t = 1000
        for alt in [650, 645, 640, 635, 631, 629, 628, 627, 626]:
            t += 100
            lines.append(f"R {t} {alt} 700 -10")
        r = smt.run_commands(self.exe, lines)
        release = r.transition("PQ_RELEASE")
        self.assertIsNotNone(release)
        self.assertLessEqual(release["alt"], 630)

    def test_sim_needs_enable_then_activate(self):
        r = smt.run_commands(self.exe, ["SIM ACTIVATE"])
        self.assertFalse(r.ok["SIM_ACTIVATE"])                 # F6: ENABLE first
        r = smt.run_commands(self.exe, ["SIM ENABLE", "SIM ACTIVATE"])
        self.assertTrue(r.ok["SIM_ACTIVATE"])


if __name__ == "__main__":
    unittest.main()
