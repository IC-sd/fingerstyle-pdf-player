"""Read regression passages from the original scores, never from recognition caches."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from header_marks import read_header
from links import resolve_document_links
from multiscale import recover_graces
from omr import recognize_selection
from printed_rhythm import bracketed_triplets
from recognizer import parse_page
import numpy as np


def bars_until(fragment, number):
    file = next(Path(r'D:\yingyong\吉他').glob(f'*{fragment}*.pdf'), None)
    if file is None:
        raise unittest.SkipTest('Local PDF corpus unavailable')
    with fitz.open(file) as pdf:
        bars = []
        meter = (4, 4)
        for page in pdf:
            info, found = parse_page(page, page.number, len(bars), meter)
            meter = info['_meter']
            bars.extend(found)
            if len(bars) >= number:
                break
        resolve_document_links({'measures': bars}, pdf)
    return file, bars


class AccuracyTests(unittest.TestCase):
    def test_bare_equal_sign_and_unrelated_numbers_are_not_metadata(self):
        ink = np.zeros((180, 350), np.uint8)
        ink[40:43, 110:137] = 1
        ink[49:52, 110:137] = 1
        ink[35:61, 149:155] = 1
        self.assertEqual(read_header(ink), {})

    def test_a_three_without_brackets_is_not_a_triplet(self):
        beats = [{'duration': .5, 'x': x} for x in (25, 50, 75)]
        bracketed_triplets(beats, [{'text': '3', 'bbox': (48, 130, 52, 140)}], [], 100, 10)
        self.assertTrue(all('tuplet' not in b for b in beats))

    def test_a_missing_stem_alone_cannot_become_a_grace(self):
        m = {'meter': [4, 4], 'rhythmSource': 'tab', 'staffGeometry': {'lines': [0,10,20,30,40,50]},
             'beats': [{'duration': 0, 'x': 10, 'notes': [{'string': 2, 'fret': 3, 'bbox': [7,7,13,13]}]},
                       {'duration': 4, 'x': 25, 'notes': [{'string': 2, 'fret': 5, 'bbox': [21,6,29,14]}]}]}
        other = deepcopy(m)
        other['beats'][0]['notes'][0]['fret'] = 2
        recover_graces(m, [m, other])
        self.assertNotIn('grace', m['beats'][0])

    def test_line_opening_and_reread_use_vector_stems_and_keep_user_structure(self):
        path, bars = bars_until('诀别书', 17)
        m = bars[4]
        self.assertEqual([b['duration'] for b in m['beats']], [1, .5, .5, 2])
        self.assertEqual(sorted((n['string'], n['fret']) for n in m['beats'][0]['notes']), [(3,0),(5,0)])
        self.assertEqual(sorted((n['string'], n['fret']) for n in bars[16]['beats'][0]['notes']), [(1,7),(6,0)])
        m['beats'] = []
        m.update(tempo=91, capo=2, repeatStart=True)
        bars[5]['confirmed'] = True
        protected = deepcopy(bars[5])
        with redirect_stdout(io.StringIO()):
            recognize_selection(path, {'measures': bars}, [m['id'], bars[5]['id']], 'optical')
        self.assertEqual((m['source'], m['tempo'], m['capo'], m['repeatStart']), ('vector', 91, 2, True))
        self.assertEqual([b['duration'] for b in m['beats']], [1, .5, .5, 2])
        self.assertEqual(protected, bars[5])

    def test_bracketed_triplets_and_dotted_rhythms(self):
        _, bars = bars_until('撒野', 48)
        self.assertEqual([b['duration'] for b in bars[46]['beats']], [1/3]*12)
        self.assertEqual([b['duration'] for b in bars[47]['beats']], [1/3]*6 + [1,.5,.5])
        self.assertEqual([b['duration'] for b in bars[17]['beats']], [.75,.75,.5,.5,1,.5])
        self.assertTrue(all(b['tuplet'] == [3,2] for b in bars[46]['beats']))

    def test_upper_curve_holds_the_first_string_without_a_new_attack(self):
        _, bars = bars_until('The Way I Still Love You', 9)
        beats = bars[0]['beats']
        self.assertEqual([b['duration'] for b in beats], [.5,.25,.25,.25,.25,.5]*2)
        self.assertEqual([(i,n['string'],n['fret']) for i,b in enumerate(beats)
                          for n in b['notes'] if n.get('tie')], [(3,1,3),(9,1,3)])
        grace = bars[8]['beats'][9]
        self.assertTrue(grace['grace'])
        self.assertEqual(grace['duration'], 0)
        self.assertFalse(bars[8]['confirmed'])

    def test_joint_staff_clef_and_single_flags(self):
        _, bars = bars_until('拼凑的断音', 6)
        for m in (bars[3], bars[5]):
            self.assertEqual([b['duration'] for b in m['beats']], [.5]*8)
            self.assertEqual([i for i,b in enumerate(m['beats']) if not b['notes']], [1,2,5,6])

    def test_a_sole_tied_open_string_is_not_an_empty_bar(self):
        _, bars = bars_until('愿与愁', 61)
        beat, = bars[60]['beats']
        note, = beat['notes']
        self.assertEqual((note['string'], note['fret'], note.get('tie'), beat['duration']), (3,0,True,4))
        self.assertFalse(bars[60]['confirmed'])
