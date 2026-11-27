"""Small DSP regressions: gain bounds, silence, stereo image and exact length."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
import numpy as np

spec = importlib.util.spec_from_file_location('voice_leveling', Path(__file__).with_name('voice_leveling.py'))
leveling = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leveling)


class LevelingTests(unittest.TestCase):
    def test_loud_passage_reduced_relative_to_quiet_passage(self):
        t = np.arange(18 * leveling.SAMPLE_RATE) / leveling.SAMPLE_RATE
        amplitude = np.where(t < 9, 0.16, 0.02)
        mono = (np.sin(2 * np.pi * 220 * t) * amplitude).astype('<f4')[:, None]
        gain = leveling.gain_envelope(mono)
        self.assertLess(float(np.median(gain[20:60])), float(np.median(gain[120:160])) - 5)
        self.assertGreaterEqual(float(gain.min()), -6 - 1e-10)
        self.assertLessEqual(float(gain.max()), 4 + 1e-10)
        self.assertLess(float(np.max(np.abs(np.diff(gain)))), 1)

    def test_silence_and_short_recordings_are_unamplified(self):
        for count in [1, 4799, 4800, 48000, 192000]:
            gain = leveling.gain_envelope(np.zeros((count, 2), dtype='<f4'))
            self.assertTrue(np.all(np.isfinite(gain)))
            np.testing.assert_array_equal(gain, 0)

    def test_stereo_relationship_and_partial_frame_are_preserved(self):
        n = leveling.SAMPLE_RATE * 4 + 719
        t = np.arange(n) / leveling.SAMPLE_RATE
        left = (0.04 * np.sin(2 * np.pi * 220 * t)).astype('<f4')
        samples = np.column_stack((left, -0.5 * left))
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / 'source.f32', Path(folder) / 'output.f32'
            samples.tofile(source)
            leveling.ride_file(source, output, 2)
            actual = np.fromfile(output, dtype='<f4').reshape(-1, 2)
        self.assertEqual(actual.shape, samples.shape)
        np.testing.assert_allclose(actual[:, 1], -0.5 * actual[:, 0], atol=1e-8)
        self.assertTrue(np.all(np.isfinite(actual)))


if __name__ == '__main__':
    unittest.main()
