"""Printed geometry regressions, including a manually read source half-note bar."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from printed_rhythm import recover_page
from recognizer import parse_page
from upstream_rhythm import Char, HALF_RING, Segment, read_rhythm


class PrintedRhythmTests(unittest.TestCase):
    def test_tonight_printed_opening(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*Call You Tonight*.pdf'), None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        with fitz.open(source) as pdf:
            measures = parse_page(pdf[0], 0, 0, (4, 4))[1]
        pickup, main = measures[:2]
        self.assertTrue(pickup.get('pickup'))
        self.assertEqual([b['duration'] for b in pickup['beats']], [.5]*4)
        self.assertEqual([b['duration'] for b in main['beats']], [.5,.5,0,.5,.5,.5,.25,.25,0,.5,.5])
        sustain = main['beats'][7]
        self.assertEqual(sustain['offset'], 2.75)
        self.assertEqual([(n['string'], n['fret'], n.get('tie')) for n in sustain['notes']], [(2,1,True)])
        for i in (2,9):
            self.assertTrue(measures[5]['beats'][i].get('grace'))
        grace, main_note = measures[2]['beats'][-2:]
        self.assertTrue(grace.get('grace'))
        self.assertEqual((grace['offset'], grace['duration'], main_note['offset'], main_note['duration']), (3.5,0,3.5,.5))
        self.assertEqual([(n['string'],n['fret'],n.get('slide')) for n in grace['notes']], [(2,3,True)])
        self.assertEqual([(n['string'],n['fret']) for n in main_note['notes']], [(2,5)])
        self.assertFalse(main['confirmed'])

    def test_closed_half_ring_preserves_short_stem_beside_hanging_notes(self):
        page = SimpleNamespace(
            segments=[Segment(30, 30, 115, 126),
                      *[Segment(x, x, 101, 126) for x in (70, 100, 130)]],
            curves=[], chars=[Char(HALF_RING, 24, 36, 55, 105)])
        marks = read_rhythm(page, 50, 100, 0, 150, 10)
        self.assertEqual([(m.x, m.units) for m in marks], [(30, 16), (70, 8), (100, 8), (130, 8)])
        # Detached ticks and parentheses do not establish half-note duration.
        page.chars = [Char('(', 24, 36, 55, 105)]
        self.assertEqual([m.x for m in read_rhythm(page, 50, 100, 0, 150, 10)], [70, 100, 130])
        page.chars = [Char(HALF_RING, 24, 36, 55, 105)]
        page.segments[0] = Segment(30, 30, 115, 133)
        self.assertEqual([m.x for m in read_rhythm(page, 50, 100, 0, 150, 10)], [70, 100, 130])

    def test_full_sum_does_not_hide_an_unread_zero_duration_beat(self):
        beats = [{'duration': n, 'denominator': 4, 'notes': [{'string': 1, 'fret': 0}], 'x': i}
                 for i, n in enumerate((2, 2, 0))]
        measure = {'meter': [4, 4], 'beats': beats, 'issues': ['未找到可识别的节奏符干'], 'confirmed': False}
        recovered = [[{**b, 'duration': n} for b, n in zip(beats, (1, 1, 2))]]
        with patch('printed_rhythm.proposals', return_value=[(3, deepcopy(recovered)), (4, deepcopy(recovered))]) as proposals:
            recover_page(None, [measure])
        proposals.assert_called_once()
        self.assertEqual([b['duration'] for b in beats], [1, 1, 2])
        self.assertFalse(measure['confirmed'])
        self.assertNotIn('未找到可识别的节奏符干', measure['issues'])
        self.assertIn('按谱面轮廓恢复时值，请对照原谱核对', measure['issues'])

    def test_scale_disagreement_keeps_original_rhythm(self):
        beats = [{'duration': 0, 'denominator': 4, 'notes': [{'string': 1, 'fret': 0}], 'x': i} for i in range(2)]
        measure = {'meter': [4, 4], 'beats': beats, 'issues': [], 'confirmed': False}
        first = [[{**b, 'duration': n} for b, n in zip(beats, (2, 2))]]
        second = [[{**b, 'duration': n} for b, n in zip(beats, (1, 3))]]
        with patch('printed_rhythm.proposals', return_value=[(3, first), (4, second)]):
            recover_page(None, [measure])
        self.assertEqual([b['duration'] for b in beats], [0, 0])
        self.assertNotIn('rhythmRecovery', measure)

    def test_real_house_31_two_circled_half_note_chords(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*House*.pdf'), None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        with fitz.open(source) as pdf:
            bars = parse_page(pdf[1], 1, 21, (4, 4))[1]
        bar = next(m for m in bars if m['number'] == 31)
        self.assertEqual([sorted((n['string'], n['fret']) for n in b['notes']) for b in bar['beats']],
                         [[(2, 0), (3, 0), (6, 3)], [(2, 2), (3, 0)]])
        self.assertEqual([b['duration'] for b in bar['beats']], [2, 2])
        self.assertEqual(bar['rhythmRecovery']['before'], [[0, 0]])
        self.assertFalse(bar['confirmed'])


    def test_real_closed_whole_note_and_single_note_half_ring(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*House*.pdf'), None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        with fitz.open(source) as pdf:
            bars = parse_page(pdf[3], 3, 66, (4, 4))[1]
        # Printed closed oval with no stem: whole-note chord on strings 3/5.
        tall = next(m for m in bars if m['number'] == 85)
        self.assertEqual([b['duration'] for b in tall['beats']], [4])
        whole = next(m for m in bars if m['number'] == 86)
        self.assertEqual([b['duration'] for b in whole['beats']], [4])
        self.assertEqual(sorted((n['string'], n['fret']) for n in whole['beats'][0]['notes']), [(3,2),(5,0)])
        # Single circled harmonic, then a grace slide and 1 + .5 + .5 beats.
        half = next(m for m in bars if m['number'] == 88)
        self.assertEqual([b['duration'] for b in half['beats']], [2,0,1,.5,.5])
        self.assertTrue(half['beats'][1]['grace'])
        self.assertTrue(half['beats'][1]['notes'][0]['slide'])
        self.assertFalse(whole['confirmed'])
        self.assertFalse(half['confirmed'])


if __name__ == '__main__': unittest.main()
