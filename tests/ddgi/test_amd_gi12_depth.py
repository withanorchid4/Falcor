"""CPU contract tests for Falcor forward-Z native GI1.2 probe filtering.

Run with python -I -m unittest discover -s tests/ddgi -p test_amd_gi12_depth.py
No GPU, Falcor imports or reference scripts are required.
"""
import math
from pathlib import Path
import unittest


def project_depth(distance, near, far):
    """D3D forward perspective clip.z/clip.w, positive view distance."""
    clip_z = far / (far - near) * distance - near * far / (far - near)
    return clip_z / distance


def linear_depth(z, near, far):
    return near * far / (far - z * (far - near))


def filter_weight(center_z, tap_z, near, far):
    center = linear_depth(center_z, near, far)
    tap = linear_depth(tap_z, near, far)
    return max(0.0, min(1.0, 1.0 - abs(tap - center) / center)) ** 8


class TestAmdGI12ForwardDepth(unittest.TestCase):
    def test_shader_uses_forward_z_formula(self):
        shader = Path(__file__).resolve().parents[2] / "Source/RenderPasses/RTXGIDDGI/AmdGI12ScreenProbes.slang"
        source = shader.read_text(encoding="utf-8")
        self.assertIn("return nf.x*nf.y/(nf.y-z*(nf.y-nf.x));", source)
        self.assertNotIn("return nf.x*nf.y/(nf.x+z*(nf.y-nf.x));", source)

    def test_projection_roundtrip_and_endpoints(self):
        near, far = 0.1, 1000.0
        self.assertAlmostEqual(project_depth(near, near, far), 0.0)
        self.assertAlmostEqual(project_depth(far, near, far), 1.0)
        self.assertAlmostEqual(linear_depth(0.0, near, far), near)
        self.assertAlmostEqual(linear_depth(1.0, near, far), far, places=7)
        for distance in (near, 1.0, 10.0, 20.0, 100.0, far):
            with self.subTest(distance=distance):
                reconstructed = linear_depth(project_depth(distance, near, far), near, far)
                self.assertTrue(math.isclose(reconstructed, distance, rel_tol=1e-10))

    def test_native_filter_weights_at_ten_and_twenty(self):
        near, far = 0.1, 1000.0
        z10 = project_depth(10.0, near, far)
        z20 = project_depth(20.0, near, far)
        self.assertGreater(z20, z10)
        self.assertAlmostEqual(filter_weight(z10, z10, near, far), 1.0)
        self.assertAlmostEqual(filter_weight(z10, z20, near, far), 0.0)
        self.assertAlmostEqual(filter_weight(z20, z10, near, far), 0.5 ** 8, places=12)
        # The obsolete reverse-Z helper gives almost identical near distances
        # for these forward-Z inputs and incorrectly accepts this depth edge.
        reverse10 = near * far / (near + z10 * (far - near))
        reverse20 = near * far / (near + z20 * (far - near))
        wrong_weight = (1.0 - abs(reverse20 - reverse10) / reverse10) ** 8
        self.assertGreater(wrong_weight, 0.95)


if __name__ == "__main__":
    unittest.main()
