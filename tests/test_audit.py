"""Independent visual references from PDFs outside the original QingTian test."""
from pathlib import Path
import sys
import unittest
import fitz
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from recognizer import parse_page, recognize


class CrossScoreAuditTests(unittest.TestCase):
    def page(self, key):
        source = next(Path(r'D:\yingyong\吉他').glob(f'*{key}*.pdf'), None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        with fitz.open(source) as pdf:
            return parse_page(pdf[0], 0, 0, (4, 4))[1]

    def notes(self, bar):
        return [sorted((n['string'], n['fret']) for n in b['notes']) for b in bar['beats']]

    def test_dense_fragmented_staff_restores_all_first_page_bars(self):
        bars = self.page('老人')
        self.assertEqual(len(bars), 15)
        self.assertEqual(self.notes(bars[0]), [[(3, 11), (4, 0)], [(4, 0)], [(3, 11), (4, 0)], [(4, 0)], [(3, 11), (4, 0)], [(3, 11), (4, 0)], [(3, 11), (4, 0)], [(3, 9), (4, 0)]])
        self.assertEqual([b['duration'] for b in bars[0]['beats']], [.5] * 8)
        self.assertEqual(self.notes(bars[1]), [[(3, f), (4, 0)] for f in [9, 9, 9, 7, 7, 7, 7, 7]])
        self.assertTrue(all(b['status'] == 'review' for b in bars))

    def test_sacred_chords_and_split_span_harmonics(self):
        bars = self.page('Sacred')
        self.assertEqual(self.notes(bars[0]), [[(3, 0), (4, 2), (5, 3)], [(2, 0)], [(3, 2), (4, 4), (5, 5)], [(2, 0)]])
        self.assertEqual([b['duration'] for b in bars[0]['beats']], [1] * 4)
        self.assertEqual(self.notes(bars[4]), [[(4, 0), (5, 3)], [(3, 0)], [(2, 0)], [(3, 2)], [(4, 0), (5, 5)], [(3, 0)], [(3, 2)], [(3, 0)]])
        self.assertEqual([b['duration'] for b in bars[4]['beats']], [.5] * 8)
        self.assertTrue(all(any(n.get('harmonic') == {'type': 'artificial', 'touch': 12} for n in b['notes']) for b in bars[4]['beats']))

    def test_refrain_mixed_rhythm_and_pull_off(self):
        bars = self.page('Refrain')
        expected = [[(1, 5), (2, 3), (6, 3)], [(3, 0)], [(1, 5), (2, 3)], [(3, 0)], [(1, 5), (2, 3)], [(3, 0)], [(1, 5), (2, 3)], [(1, 3)], [(2, 3)], [(3, 0)]]
        for bar in bars[:2]:
            self.assertEqual(self.notes(bar), expected)
            self.assertEqual([b['duration'] for b in bar['beats']], [.5] * 6 + [.25] * 4)
            self.assertTrue(bar['beats'][6]['hammerToNext'])

    def test_house_first_two_bars_against_visual_reference(self):
        bars = self.page('House')
        self.assertEqual(self.notes(bars[0]), [[(2, 3), (3, 0), (6, 3)], [(2, 3)], [(2, 3)], [(2, 2)], [(6, 3)], [(3, 2)], [(3, 2)], [(2, 3)]])
        self.assertEqual(self.notes(bars[1]), [[(2, 3), (3, 2), (5, 0)], [(3, 2)], [(3, 2)], [(4, 2)], [(4, 4), (5, 0)], [(4, 2)], [(4, 4)], [(4, 2)]])
        self.assertTrue(all(b['duration'] == .5 for bar in bars[:2] for b in bar['beats']))

    def test_sincerely_arpeggio_rest_dot_and_capo_changes(self):
        bars = self.page('Sincerely')
        self.assertEqual(bars[0]['beats'][0].get('stroke'), 'down')
        self.assertEqual(bars[2]['beats'][0].get('stroke'), 'down')
        self.assertEqual(bars[7].get('capo'), 2)
        self.assertEqual(bars[7].get('tempo'), 120)
        self.assertEqual(bars[21].get('capo'), 7)
        self.assertEqual(bars[8]['beats'][-1]['duration'], 1.5)
        self.assertEqual(bars[8]['beats'][-1]['notes'], [])

    def test_explicit_chinese_special_tuning_is_recovered_but_still_requires_confirmation(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*诀别书*.pdf'), None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        doc = recognize(source)
        self.assertEqual(doc['tuning'], [62, 60, 55, 48, 40, 33])
        self.assertFalse(doc['settingsConfirmed'])

    def test_real_two_page_navigation_has_ending_ranges_and_ds_coda_targets(self):
        source=next(Path(r'D:\yingyong\吉他').glob('*诀别书*.pdf'),None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        doc=recognize(source); bars=doc['measures']
        self.assertEqual([m['number'] for m in bars if m.get('segno')],[19])
        self.assertEqual([m['number'] for m in bars if m.get('coda')],[52])
        self.assertTrue(bars[34]['toCoda'])
        self.assertEqual(bars[50]['navigation'],{'kind':'ds','ending':'coda'})
        self.assertEqual([m.get('endings') for m in bars[14:18]],[[1],[1],[2],[2]])
        self.assertTrue(bars[8]['repeatStart']); self.assertEqual(bars[15]['repeatEnd'],2)


if __name__ == '__main__': unittest.main()
