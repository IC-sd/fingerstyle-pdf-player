from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from raster import detect_layout, locate_measures


def page_fixture(blank=False, rotation=0):
    width, height = 400, 300
    image = bytearray([255]) * (width * height)
    def line(x0, y0, x1, y1):
        for y in range(y0, y1 + 1):
            image[y * width + x0:y * width + x1 + 1] = bytes(x1 - x0 + 1)
    if not blank:
        for y in range(80, 181, 20):
            line(40, y, 360, y)
        for x in [40, 200, 360]:
            line(x, 80, x, 180)
        # Full-height note stems extend below the last string. An incomplete
        # stem and a digit interruption must not create additional measures.
        line(100, 80, 100, 235)
        line(140, 80, 140, 235)
        line(260, 120, 260, 235)
        image[120 * width + 140:125 * width + 140:width] = bytes([255]) * 5
    pix = SimpleNamespace(width=width, height=height, samples=bytes(image))
    return SimpleNamespace(rotation=rotation, rect=fitz.Rect(0, 0, width * 72 / 200, height * 72 / 200), get_pixmap=lambda **_: pix)


class RasterTests(unittest.TestCase):
    def test_bar_boundaries_reject_full_height_stems_and_digit_interruptions(self):
        result = detect_layout(page_fixture())
        self.assertEqual(len(result), 1)
        self.assertEqual([round(x * 200 / 72) for x in result[0]["boundaries"]], [40, 200, 360])

    def test_layout_never_invents_audio_notes(self):
        measures = locate_measures(page_fixture(), 2, 10, (3, 4))
        self.assertEqual([m["number"] for m in measures], [11, 12])
        self.assertTrue(all(m["page"] == 2 and m["meter"] == [3, 4] and m["beats"] == [] and not m["confirmed"] for m in measures))

    def test_blank_and_rotated_pages_are_not_guessed(self):
        self.assertEqual(detect_layout(page_fixture(blank=True)), [])
        self.assertEqual(detect_layout(page_fixture(rotation=90)), [])

    def test_mixed_standard_and_tab_staffs_use_only_tab_rows(self):
        path = next(Path(r"D:\yingyong\吉他").glob("拼凑的断音.pdf"), None)
        if path is None:
            self.skipTest("Local PDF corpus unavailable")
        with fitz.open(path) as document:
            result = detect_layout(document[0])
            self.assertEqual(len(result), 5)
            self.assertEqual([len(staff["boundaries"]) - 1 for staff in result], [3] * 5)


if __name__ == "__main__":
    unittest.main()
