from __future__ import annotations

import sys
import unittest
from pathlib import Path
from statistics import median

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from atomic_primitives import _component_records, _group_text, _proposal


def exhaustive_lines(boxes):
    """Reference sweep over every previous line for eligible glyphs."""
    lines = []
    for i in sorted(range(len(boxes)), key=lambda i: (boxes[i][1] + boxes[i][3], *boxes[i][::2], boxes[i][3])):
        x, y, w, h = boxes[i]
        choices = []
        for j, line in enumerate(lines):
            height = median(boxes[k][3] for k in line)
            distance = abs(y + h - median(boxes[k][1] + boxes[k][3] for k in line))
            a, b, c, d = max((boxes[k] for k in line), key=lambda rect: rect[0])
            overlap = max(0, min(b + d, y + h) - max(b, y)) / min(d, h)
            gap = max(0, max(a, x) - min(a + c, x + w))
            tolerance, spacing = max(2, height / 4), max(4, height * 1.5)
            if distance <= tolerance and overlap >= .5 and gap <= spacing:
                choices.append((.5 * distance / tolerance + .3 * (1 - overlap) + .2 * gap / spacing, j))
        if choices:
            lines[min(choices)[1]].append(i)
        else:
            lines.append([i])
    return [line for line in lines if len(line) >= 2]


class PrimitiveEquivalenceTests(unittest.TestCase):
    def test_local_component_masks_equal_full_frame(self) -> None:
        mask = np.zeros((90, 110), np.uint8)
        cv2.rectangle(mask, (0, 0), (109, 89), 1, 2)
        mask[9:86:7, 10:100:8] = 1
        mask[10:87:7, 10:100:8] = 1
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        expected = sorted(range(1, count), key=lambda i: tuple(stats[i, [1, 0, 2, 3]]))
        for record, i in zip(_component_records(mask), expected, strict=True):
            x, y, w, h, area = stats[i]
            self.assertEqual(record["bbox"], (x, y, w, h))
            self.assertEqual(record["area"], area)
            np.testing.assert_array_equal(record["mask"], (labels == i)[y:y+h, x:x+w])

    def test_sweep_equivalence_at_boundaries_and_ties(self) -> None:
        rng = np.random.default_rng(97)
        boxes = [(0, 0, 6, 64), (8, 16, 6, 64), (16, 33, 6, 64),
                 (120, 0, 8, 64), (120, 17, 4, 64), (120, 18, 6, 64)]
        boxes += [(int(x), int(y), 6, int(h)) for x, y, h in
                  rng.integers((0, 100, 4), (200, 380, 65), size=(230, 3))]
        parts = [dict(bbox=box, mask=rng.random((box[3], box[2])) > .25) for box in boxes]
        groups, used = _group_text(parts, 500 * 500)
        lines = exhaustive_lines(boxes)
        self.assertEqual(used, {i for line in lines for i in line})
        for group, line in zip(groups, lines, strict=True):
            frame = np.zeros((500, 500), bool)
            glyphs = [boxes[i] for i in line]
            for i in line:
                x, y, w, h = boxes[i]
                frame[y:y+h, x:x+w] |= parts[i]["mask"]
            x, y, w, h = cv2.boundingRect(np.array([(a + dx, b + dy) for a, b, c, d in glyphs
                                                    for dx, dy in ((0, 0), (c - 1, d - 1))], np.int32))
            expected = _proposal("glyph_group", (x, y, w, h), frame[y:y+h, x:x+w], glyph_bboxes=glyphs)
            np.testing.assert_array_equal(group.pop("mask"), expected.pop("mask"))
            self.assertEqual(group, expected)
