from __future__ import annotations

import subprocess
import unittest
from unittest.mock import MagicMock, patch

from corsair_hs80.audio_ctl import get_audio_state


class AudioControlTests(unittest.TestCase):
    @patch("corsair_hs80.audio_ctl._run_wpctl")
    def test_reads_volume_and_muted_marker(self, run_wpctl: MagicMock) -> None:
        run_wpctl.return_value = subprocess.CompletedProcess(
            args=["wpctl"], returncode=0, stdout="Volume: 0.42 [MUTED]\n", stderr=""
        )
        state = get_audio_state()
        self.assertTrue(state.available)
        self.assertEqual(state.volume, 0.42)
        self.assertTrue(state.muted)

    @patch("corsair_hs80.audio_ctl._run_wpctl")
    def test_missing_sink_returns_safe_unavailable_state(self, run_wpctl: MagicMock) -> None:
        run_wpctl.return_value = subprocess.CompletedProcess(
            args=["wpctl"], returncode=1, stdout="", stderr="No such entity"
        )
        state = get_audio_state()
        self.assertFalse(state.available)
        self.assertIsNone(state.volume)
        self.assertEqual(state.error, "No such entity")


if __name__ == "__main__":
    unittest.main()
