import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from recognizer import recognize


class RecognitionTests(unittest.TestCase):
    def test_qingtian_first_eight_bars_against_visual_reference(self):
        path = next(Path(r"D:\yingyong\吉他").glob("晴天*.pdf"), None)
        if path is None:
            self.skipTest("Local PDF corpus unavailable")
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        score = recognize(path)
        self.assertEqual(score["bpm"], 140)
        self.assertEqual(score["tuning"], [64, 59, 55, 50, 45, 40])
        self.assertEqual(score["measures"][0]["status"], "ready")
        self.assertEqual([(b["notes"][0]["string"], b["notes"][0]["fret"]) for b in score["measures"][0]["beats"]], [(4, 2), (3, 0), (2, 3), (3, 0)])
        reference = [[1, 1, 1, 1], [1, .5, .5, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1], [1, .5, .5, 1, 1], [1, 1, 1, 1], [.5] * 8]
        for measure, durations in zip(score["measures"][:8], reference):
            self.assertEqual([b["duration"] for b in measure["beats"]], durations)
            self.assertEqual(measure["status"], "ready")
        self.assertEqual(score["measures"][8]["status"], "review")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_image_pdf_candidates_require_confirmation(self):
        path = next(Path(r"D:\yingyong\吉他").glob("*Amnesia*.pdf"), None)
        if path is None:
            self.skipTest("Local PDF corpus unavailable")
        result = recognize(path)
        self.assertEqual(len([m for m in result["measures"] if m["page"] == 0]), 16)
        self.assertTrue(all(m["status"] == "review" and not m["confirmed"] for m in result["measures"]))
        self.assertTrue(any(m['beats'] for m in result['measures']))
        self.assertTrue(all(p["kind"] == "image" for p in result["pages"]))

    def test_special_tuning_requires_confirmation(self):
        path = next(Path(r"D:\yingyong\吉他").glob("*诀别书*.pdf"), None)
        if path is None:
            self.skipTest("Local PDF corpus unavailable")
        result = recognize(path)
        self.assertEqual(result["capo"], 5)
        self.assertFalse(result["settingsConfirmed"])
        self.assertTrue(any("调弦" in issue for issue in result["settingsIssues"]))


if __name__ == "__main__":
    unittest.main()
