"""Printed fret/curve overlap and conservative rejection regressions."""
from pathlib import Path
import sys
import unittest

import cv2
import fitz
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from optical import separate_digit_curve, slide_direction
from recognizer import parse_page


class AttachedCurveTests(unittest.TestCase):
    def test_slide_is_one_directed_stroke_through_the_string(self):
        slash = np.zeros((12,14),np.uint8)
        cv2.line(slash,(3,11),(10,0),1,2)
        slash[6] = 1
        self.assertEqual(slide_direction(slash,6,20), 1)
        self.assertEqual(slide_direction(slash[:,::-1],6,20), -1)
        self.assertEqual(slide_direction(slash | slash[:,::-1],6,20), 0)
        stem = np.zeros_like(slash)
        stem[:,7] = 1
        self.assertEqual(slide_direction(stem,6,20), 0)

    def test_real_touch_digit_connected_to_a_tie_keeps_its_full_height(self):
        # Original connected component at 3x; the arc starts above the 9.
        rows = ['..........####....', '.........######...', '..####..########..',
                '.########......##.', '###..###........##', '##....##.........#',
                '##....##..........', '##....###.........', '###..####.........',
                '.########.........', '..###.##..........', '......##..........',
                '##....##..........', '###..##...........', '.######...........']
        mask = np.array([[v == '#' for v in row] for row in rows], np.uint8)
        start, width, (char, score, _) = separate_digit_curve(mask, 18.9)
        self.assertEqual(char, '9')
        self.assertEqual(start, 0)
        self.assertGreaterEqual(width, 8)
        self.assertGreater(score, .78)

    def test_two_digits_vertical_stems_and_empty_arcs_are_not_frets(self):
        masks = []
        digits = np.zeros((22, 40), np.uint8)
        cv2.putText(digits, '19', (0,18), cv2.FONT_HERSHEY_SIMPLEX, .7, 1, 1)
        masks.append(digits)
        arc = np.zeros((20, 35), np.uint8)
        cv2.ellipse(arc, (17,19), (15,15), 0, 180, 360, 1, 1)
        masks.append(arc)
        stem = np.zeros((20, 35), np.uint8)
        cv2.line(stem, (4,0), (4,19), 1, 1)
        cv2.line(stem, (4,0), (30,0), 1, 2)
        masks.append(stem)
        # Actual staff/stem intersection at Amnesia 49, string 2 (3x).
        # Cropping it produced a convincing "1" in the rejected trial.
        rows = ['.....#.............','....##.............','....##.............',
                '....##.............','....##.............','....###............',
                '###################',*['....##.............']*8]
        masks.append(np.array([[v=='#' for v in row] for row in rows],np.uint8))
        for mask in masks:
            self.assertIsNone(separate_digit_curve(mask, 24))

    def test_actual_dense_harmonics_keep_both_repeated_attacks(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*Amnesia*pdf'), None)
        if source is None: self.skipTest('Local PDF corpus unavailable')
        with fitz.open(source) as pdf:
            _, bars = parse_page(pdf[0], 0, 0, (4,4))
        bar = bars[3]
        self.assertEqual([[(n['string'],n['fret']) for n in b['notes']] for b in bar['beats']],
                         [[(2,7),(6,7)],[(3,7)],[(3,7)],[(3,7)],[(2,7)],[(2,7),(6,7)],[(3,7)],[(2,2),(5,0)],[(2,3)]])
        self.assertTrue(all(n['harmonic']['touch'] == 12 for b in bar['beats'] for n in b['notes'] if n['string'] in (2,3)))
        self.assertFalse(any(u.get('raw') in ('7<1','>') for u in bar['unresolved']))
        # Two separate attacks precede the small arc from the second touch
        # to the empty eighth-note stem. Only that last stem is a continuation.
        first, second, held = bar['beats'][1:4]
        self.assertEqual([b['duration'] for b in (first, second, held)], [.25, .25, .5])
        self.assertFalse(any(b['notes'][0].get('tie') for b in (first, second)))
        self.assertTrue(held['notes'][0]['tie'])
        self.assertEqual(held['notes'][0]['linkEvidence']['state'], 'inferred')
        self.assertEqual(sum(b['duration'] for b in bar['beats']), 4)
        self.assertFalse(bar['confirmed'])
        self.assertEqual(bar['status'], 'review')


if __name__ == '__main__': unittest.main()
