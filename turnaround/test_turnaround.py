import tempfile
import unittest
from pathlib import Path
import numpy as np
from PIL import Image
from consensus import build, fuse, register
from check import audit


class TestTurnaround(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mask = np.zeros((120, 120), bool)
        self.mask[10:110, 40:80] = True

    def test_consensus_rejects_outlier(self):
        a = register(self.mask, 96)
        b = np.roll(a, 10, axis=1)
        np.testing.assert_array_equal(fuse([a, a, b]) > 0, a)

    def test_hull(self):
        for name, width in [("front", 40), ("left", 20)]:
            m = np.zeros_like(self.mask)
            m[10:110, 40 : 40 + width] = True
            (self.root / name).mkdir()
            Image.fromarray(m).save(self.root / name / "1.png")
        report = build(self.root, self.root / "out", 100, 100)
        np.testing.assert_allclose(report["xyz_mm"], [40, 20, 100], atol=1)
        self.assertGreater(report["triangles"], 0)

    def test_missing_profiles(self):
        with self.assertRaises(ValueError):
            build(self.root, self.root / "out", 100, 96)

    def test_consistency(self):
        for view in ["front", "rear", "left", "right", "top", "bottom"]:
            m = np.zeros_like(self.mask)
            if view in ("top", "bottom"):
                m[40:80, 40:80] = True
            else:
                m = self.mask
            im = Image.new("RGBA", (120, 120))
            im.putalpha(Image.fromarray(m.astype("uint8") * 255))
            im.save(self.root / (view + ".png"))
        self.assertEqual(audit(self.root, 1)["status"], "PASS")
        im.putalpha(Image.fromarray(np.roll(m, 10, axis=0).astype("uint8") * 255))
        im.save(self.root / "bottom.png")
        self.assertEqual(audit(self.root, 1)["status"], "REVIEW")


if __name__ == "__main__":
    unittest.main()
