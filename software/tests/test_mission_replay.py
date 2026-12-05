"""Host test: replays every profile in software/tests/profiles/ through the
container's real flight code (see replay_mission.py) and requires the hard
checks to pass. Never opens a port or flashes a board.

Late-release warnings are printed but don't fail this test: how late is
acceptable is a team decision (replay_mission.py --strict to enforce one).

Run from the repository root:
    python3 -m unittest discover -s software/tests -p 'test_mission_replay.py' -v
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import replay_mission  # noqa: E402

PROFILES = sorted((HERE / "profiles").glob("*.txt"))


class MissionReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="cansat-replay-tests-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.exe = replay_mission.build(cls.temp.name)

    def test_profiles_exist(self):
        self.assertGreater(len(PROFILES), 0, "run software/tests/make_profiles.py")

    def test_every_profile_passes(self):
        for path in PROFILES:
            with self.subTest(profile=path.name):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    ok = replay_mission.replay_file(self.exe, path)
                self.assertTrue(ok, out.getvalue())


if __name__ == "__main__":
    unittest.main()
