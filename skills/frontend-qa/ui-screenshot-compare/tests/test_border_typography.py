import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from atomic_primitives import extract_primitives


class BorderTypographyTest(unittest.TestCase):
    def test_border_thickness_does_not_change_glyph_groups(self):
        def glyphs(thickness, label="Save"):
            image = np.full((480, 720, 3), 245, np.uint8)
            image[180:223, 120:229] = 25
            image[180 + thickness:223 - thickness, 120 + thickness:229 - thickness] = 210
            cv2.putText(image, label, (146, 208), cv2.FONT_HERSHEY_SIMPLEX, .55, (20, 20, 20), 1)
            primitives = extract_primitives(image, np.ones(image.shape[:2], bool))
            return [(node["bbox"], node["mask"].tobytes()) for node in primitives["proposals"]
                    if node["kind"] == "glyph_group"]

        original = glyphs(2)
        self.assertTrue(original)
        self.assertEqual(glyphs(5), original)
        self.assertNotEqual(glyphs(5, "Send"), original)
