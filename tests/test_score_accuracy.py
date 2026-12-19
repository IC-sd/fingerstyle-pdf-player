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
from joint_rhythm import tied_groups, single_beam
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

    def test_unpaired_heads_and_plain_staff_lines_cannot_create_ties(self):
        ink = np.zeros((110,140), np.uint8)
        ink[50:52] = 1
        groups = [[dict(x=25, string=1, fret=5, bbox=[21,82,29,92])]]
        heads = [dict(x=x,y=45,direction=-1) for x in (25,75)]
        self.assertEqual(tied_groups(ink, heads, groups, [], 10, []), groups)
        self.assertFalse(single_beam(ink,25,50,75,50,10,-1))
        ink[50:55] = 1
        self.assertTrue(single_beam(ink,25,50,75,50,10,-1))
        ink[58:63] = 1
        self.assertFalse(single_beam(ink,25,50,75,50,10,-1))

    def test_joint_staff_clef_flags_chord_holds_and_muted_beams(self):
        _, bars = bars_until('拼凑的断音', 54)
        self.assertEqual(len(bars),54)
        for m in bars:
            self.assertAlmostEqual(sum(b['duration'] for b in m['beats']),4, msg=m['number'])
            self.assertTrue(all(b.get('grace') or b['duration']>0 for b in m['beats']))
        for m in (bars[3], bars[5]):
            self.assertEqual([b['duration'] for b in m['beats']], [.5]*8)
            self.assertEqual([i for i,b in enumerate(m['beats']) if not b['notes']], [1,2,5,6])
        for number in (8,9,29,31,35,43,46):
            self.assertEqual([b['duration'] for b in bars[number-1]['beats']], [.5]*8)
        self.assertEqual([b['duration'] for b in bars[27]['beats']], [1,1,.5,.5,.5,.5])
        self.assertEqual([b['duration'] for b in bars[22]['beats']], [1]*4)
        def column(number,index):
            return sorted((n['string'],n['fret'],bool(n.get('tie'))) for n in bars[number-1]['beats'][index]['notes'])
        self.assertEqual(column(8,5), [(1,5,True),(4,0,True)])
        self.assertEqual(column(28,0), [(1,5,True),(4,0,True)])
        self.assertEqual(column(29,3), [(1,3,True),(2,0,True),(5,3,False)])
        self.assertEqual(column(29,5), [(1,5,True),(2,0,True)])
        self.assertEqual(column(46,1), [(5,2,True)])
        self.assertEqual(column(46,5), [(6,0,True)])
        self.assertEqual(column(43,3), [(1,5,False)])
        self.assertEqual(sorted(n['string'] for n in bars[8]['beats'][-1]['notes'] if n.get('dead')), [3,4])

    def test_fireworks_numbered_slides_harmonics_and_arpeggio(self):
        _, bars = bars_until('打上花火', 105)
        self.assertEqual(len(bars),105)
        for m in bars:
            self.assertAlmostEqual(sum(b['duration'] for b in m['beats']),4,msg=m['number'])
            self.assertTrue(all(b.get('grace') or b['duration']>0 for b in m['beats']))
        slides = bars[22]['beats']
        self.assertEqual([next(n['fret'] for n in b['notes'] if n['string']==1) for b in slides], [7,3,3,7,5,3,3])
        self.assertEqual([b['duration'] for b in slides], [.5]*6+[1])
        for number in (27,58,67,88):
            grace, = [b for b in bars[number-1]['beats'] if b.get('grace')]
            self.assertTrue(grace['notes'][0]['slide'])
            self.assertEqual(grace['notes'][0]['fret'],10)
        harmonics = [n for b in bars[33]['beats'] for n in b['notes'] if n.get('harmonic')]
        self.assertEqual([n['fret'] for n in harmonics], [2,0,3,0]*2)
        self.assertTrue(all(n['harmonic']['touch']==12 for n in harmonics))
        self.assertEqual([b['duration'] for b in bars[62]['beats']], [1]*4)
        self.assertEqual([b['duration'] for b in bars[84]['beats']], [3,.5,.25,.25])
        self.assertEqual(sorted((n['string'],n['fret']) for n in bars[84]['beats'][0]['notes']), [(1,2),(2,3),(3,2),(4,0)])

    def test_a_sole_tied_open_string_is_not_an_empty_bar(self):
        _, bars = bars_until('愿与愁', 60)
        self.assertEqual(sum(b['duration'] for b in bars[43]['beats']),4)
        beat, = bars[59]['beats']
        note, = beat['notes']
        self.assertEqual((note['string'], note['fret'], note.get('tie'), beat['duration']), (3,0,True,4))
        self.assertFalse(bars[59]['confirmed'])
