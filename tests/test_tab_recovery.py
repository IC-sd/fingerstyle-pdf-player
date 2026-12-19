"""Independent raster checks for unstemmed hits, without private PDF fixtures."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from tab_recovery import body_hits
from multiscale import discard_isolated_stem


class StemConsensusTests(unittest.TestCase):
    def test_two_independent_readings_must_agree_on_the_surrounding_chord(self):
        chord = [dict(string=1, raw='3'), dict(string=3, raw='4')]
        result = dict(staffGeometry=dict(lines=list(range(0, 51, 10))),
                      beats=[dict(x=40, duration=.25, notes=deepcopy(chord))])
        other = deepcopy(result)
        alternate = deepcopy(result)
        result['beats'][0]['notes'].append(dict(string=2, raw='1', bbox=[39,6,41,14]))
        original = deepcopy(result)
        alternate['beats'][0]['notes'][0]['raw'] = '5'
        discard_isolated_stem(result, [result, other, alternate])
        self.assertEqual(result, original)
        alternate['beats'][0]['notes'][0]['raw'] = '3'
        discard_isolated_stem(result, [result, other, alternate])
        self.assertEqual(result['beats'][0]['notes'], chord)



class PercussiveBreakTests(unittest.TestCase):
    def setUp(self):
        self.rows = list(range(90, 181, 18))
        self.ink = np.zeros((280, 480), dtype=np.uint8)
        self.ink[self.rows, 10:440] = 1

        # The staff has no pitch digits. Four crosses span all six strings.
        for x in (88, 152, 200, 376):
            for dx in (-16, 16):
                cv2.line(self.ink, (x-dx, 90), (x+dx, 180), 1, 3)
        for x in (40, 296, 328):
            for dx, dy in ((0, 6), (5, 3), (5, -3)):
                cv2.line(self.ink, (x-dx, 202-dy), (x+dx, 202+dy), 1)

        self.events = []
        for x in (40, 120, 232, 264, 296, 328):
            notes = [dict(string=s, dead=True) for s in (4, 5, 6)] if x in (120, 232) else []
            self.events.append(dict(x=x, duration=.5 if x in (40, 328) else .25, notes=notes))

    def recover(self, right=440):
        body_hits(self.ink, self.rows, 18, 10, right, self.events, [4, 4])

    def test_crosses_and_stars_interleave_with_independent_rest(self):
        self.recover()
        self.assertEqual([e['duration'] for e in self.events], [.5,.25,.25,.5,.25,.25,.25,.25,.5,1])
        self.assertEqual([e.get('percussion') for e in self.events],
                         ['tap','slap',None,'slap','slap',None,None,'tap','tap','slap'])
        self.assertEqual([e['x'] for e in self.events if e['notes']], [120, 232])

    def test_inconsistent_spacing_cannot_spend_the_remaining_beats(self):
        self.events[1]['x'] += 12
        original = deepcopy(self.events)
        self.recover()
        self.assertEqual(self.events, original)

    def test_short_final_gap_does_not_imply_a_quarter_hit(self):
        original = deepcopy(self.events)
        self.recover(right=410)
        self.assertEqual(self.events, original)

    def test_pitched_chord_and_missing_stars_each_block_the_inference(self):
        self.events[1]['notes'][0]['dead'] = False
        original = deepcopy(self.events)
        self.recover()
        self.assertEqual(self.events, original)
        self.events[1]['notes'][0]['dead'] = True
        self.ink[190:] = 0
        original = deepcopy(self.events)
        self.recover()
        self.assertEqual(self.events, original)
