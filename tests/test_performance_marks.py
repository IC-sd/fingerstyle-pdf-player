"""Independent examples of vector glyphs and raster playing marks."""
import sys
import unittest
from pathlib import Path

import cv2
import fitz
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from performance_marks import check_system
from vector_techniques import read_vector_techniques


class PerformanceMarksTests(unittest.TestCase):
    def setUp(self):
        self.rows = list(range(100, 201, 20))
        self.beats = [dict(x=x, duration=.5, notes=[dict(string=2, fret=7), dict(string=5, fret=2)])
                      for x in (40, 130, 220, 310)]
        self.bar = dict(beats=self.beats, bbox=[0, 0, 350, 320], rhythmSource='tab')

    @staticmethod
    def glyph(char, x, y):
        return dict(c=char, bbox=[x-5, y-5, x+5, y+5])

    def vector(self, chars, drawings=(), extra=()):
        spans = [dict(text=''.join(c['c'] for c in chars), chars=chars), *extra]
        read_vector_techniques([self.bar], spans, drawings, self.rows, 20)

    def test_individual_star_positions_and_distinct_times_for_brushes(self):
        self.vector([self.glyph('\ue842', 40, 277), self.glyph('\ue842', 130, 277),
                     self.glyph('\ue842', 220, 73), self.glyph('\ue612', 220, 56),
                     self.glyph('\ue610', 310, 65), self.glyph('\ue842', 280, 277)])
        self.assertEqual([b.get('percussion') for b in self.beats], ['tap', 'tap', 'slap', None])
        self.assertEqual([b.get('stroke') for b in self.beats], [None, None, 'up', 'down'])

    def test_straight_arrow_requires_shaft_and_wavy_arrow_requires_curls(self):
        shaft = dict(items=[('l',)], rect=fitz.Rect(22, 120, 22, 180))
        self.vector([self.glyph('\ueb78', 22, 110), self.glyph('\ueb78', 112, 110),
                     self.glyph('\ueaae', 204, 110), self.glyph('\ueaaa', 204, 140),
                     self.glyph('\ueaaa', 204, 156), self.glyph('\ueaae', 294, 110)], [shaft])
        self.assertEqual([b.get('stroke') for b in self.beats], ['down', None, 'down', None])
        self.assertEqual([bool(b.get('arpeggio')) for b in self.beats], [False, False, True, False])

    def test_curves_at_the_fretted_string_are_required_for_half_bend(self):
        def curve(x, y, u, v):
            return dict(items=[('c',fitz.Point(x,y),None,None,fitz.Point(u,v))],
                        rect=fitz.Rect(x,min(y,v),u,max(y,v)))
        marks = [dict(text='½', bbox=[60,45,70,55])]
        rises = [curve(48,114,65,74)]
        self.vector([], rises, marks)
        self.assertFalse(any(n.get('bendRelease') for n in self.beats[0]['notes']))
        self.vector([], rises + [curve(65,64,85,104)], marks)
        self.assertEqual([n['string'] for n in self.beats[0]['notes'] if n.get('bendRelease')], [2])

    def test_repeated_harmonic_requires_matching_ink_on_same_string(self):
        gray = np.full((320, 450), 255, np.uint8)
        beats = []
        for i in range(5):
            x = 40 + i * 80
            note = dict(string=2, fret=3, raw='3<15>', harmonic=dict(type='artificial', touch=12))
            beats.append(dict(x=x, duration=.5, notes=[note]))
            for digit, offset in zip('3115', (-4, 6, 18, 30)):
                cv2.putText(gray, digit, (x+offset, 126), cv2.FONT_HERSHEY_SIMPLEX, .5, 0, 2)
        last = beats[-1]['notes'][0]
        last.update(raw='1<15>', fret=1, harmonic=dict(type='artificial', touch=14))
        bar = dict(self.bar, beats=beats, bbox=[0, 0, 450, 320])
        staff = dict(ys=self.rows, gap=20)
        changed = gray.copy()
        changed[110:130, 355:365] = 255
        check_system([bar], [], changed, None, staff, 1, None)
        self.assertEqual(last['raw'], '1<15>')
        last['string'] = 3
        check_system([bar], [], gray, None, staff, 1, None)
        self.assertEqual(last['raw'], '1<15>')
        last['string'] = 2
        check_system([bar], [], gray, None, staff, 1, None)
        self.assertEqual((last['raw'], last['fret'], last['harmonic']['touch']), ('3<15>', 3, 12))

    def test_two_aligned_stars_can_confirm_each_other_across_a_barline(self):
        gray = np.full((320,350), 255, np.uint8)
        def star(x):
            for a,b in ((0,7),(6,4),(6,-4)):
                cv2.line(gray, (x-a,270-b), (x+a,270+b), 0, 2)
        bars = [dict(self.bar, beats=self.beats[:2], bbox=[0,0,175,320]),
                dict(self.bar, beats=self.beats[2:], bbox=[175,0,350,320])]
        staff = dict(ys=self.rows, gap=20)
        star(40)
        star(250)
        check_system(bars, [], gray, None, staff, 1, None)
        self.assertFalse(any(b.get('percussion') for b in self.beats))
        star(310)
        check_system(bars, [], gray, None, staff, 1, None)
        self.assertEqual([b.get('percussion') for b in self.beats], ['tap', None, None, 'tap'])
