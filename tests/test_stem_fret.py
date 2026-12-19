"""Keep full stem context while distinguishing a clipped line from fret 1."""
from pathlib import Path
import hashlib
import sys
import unittest

import fitz
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from optical import clipped_stem_fragment, line_notes, read_glyph
from recognizer import parse_page


def mask(rows):
    return np.asarray([[pixel == '#' for pixel in row] for row in rows], np.uint8)


# The source Luvsic band at 3x: only a thin core plus string-line residue.
STEM = mask(['.##.']*6 + ['####'] + ['.##.']*8)
# A real printed 1 from the immediately preceding source bar.
ONE = mask(['....##', '...###', '..####', '.#####', '######', '#...##'] + ['....##']*9)


def fixture(glyph, y, tail=0):
    rows = [41.4 + n*20 for n in range(6)]
    ink = np.zeros((210, 240), np.uint8)
    for row in rows:
        ink[round(row), 10:230] = 1
    # TAB exporters interrupt a string beneath its fret/notation ink.
    ink[round(rows[-1]), 98:112] = 0
    x = 100
    ink[y:y+len(glyph), x:x+glyph.shape[1]] |= glyph
    if tail:
        core = int(glyph.sum(axis=0).argmax())
        ink[y+len(glyph):y+len(glyph)+tail, x+core:x+core+2] = 1
    return ink, rows, x


class StemFretTests(unittest.TestCase):
    def test_wide_ambiguous_mark_stays_locatable_and_does_not_add_an_attack(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*Broken Heart*pdf'), None)
        if source is None:
            self.skipTest('Local PDF corpus unavailable')
        with fitz.open(source) as pdf:
            bar = parse_page(pdf[0], 0, 0, (4, 4))[1][8]
        self.assertEqual(sorted((n['string'], n['fret']) for n in bar['beats'][7]['notes']), [(1, 3), (3, 0)])
        self.assertTrue(any(u.get('string') == 4 and u['raw'] == '6' and u['bbox'] for u in bar['unresolved']))
        self.assertFalse(bar['confirmed'])

    def test_band_classifier_one_is_rejected_when_full_ink_is_a_continuing_stem(self):
        self.assertEqual(read_glyph(STEM)[0], '1', 'This is the original OCR false positive')
        ink, rows, _ = fixture(STEM, 136, tail=35)
        notes, _, _ = line_notes(ink, rows, 20, 10, 230)
        self.assertFalse(any(note['string'] == 6 and note['fret'] == 1 for note in notes))

    def test_an_isolated_narrow_one_is_not_globally_filtered(self):
        ink, rows, _ = fixture(STEM, 134)
        notes, _, _ = line_notes(ink, rows, 20, 10, 230)
        self.assertIn((6, 1), [(note['string'], note['fret']) for note in notes])

    def test_true_one_and_attached_short_stem_keep_the_digit(self):
        for tail in (0, 8):
            with self.subTest(stemLength=tail):
                ink, rows, _ = fixture(ONE, 135, tail=tail)
                notes, _, _ = line_notes(ink, rows, 20, 10, 230)
                self.assertIn((6, 1), [(note['string'], note['fret']) for note in notes])

    def test_digit_head_outside_the_string_row_prevents_stem_rejection(self):
        ink, rows, x = fixture(STEM, 136, tail=35)
        self.assertTrue(clipped_stem_fragment(STEM, ink, x, 136, rows[-1], 20, 151))
        hooked = STEM.copy()
        hooked[0:2, 0] = 1
        ink[136:151, x:x+4] = hooked
        self.assertFalse(clipped_stem_fragment(hooked, ink, x, 136, rows[-1], 20, 151))

    def test_original_luvsic_opening_keeps_true_ones_without_the_extra_low_note(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*Luvsic*pdf'), None)
        if source is None:
            self.skipTest('Local PDF corpus unavailable')
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        with fitz.open(source) as pdf:
            bars = parse_page(pdf[0], 0, 0, (4, 4))[1]
        # Read from the original opening: the second group of bar 2 has only
        # string 5 fret 7. Its following down-stem is not string 6 fret 1.
        expected = [[(6, 1), (5, 3), (3, 2), (6, 3), (5, 5), (3, 4)],
                    [(6, 5), (5, 7), (4, 7), (4, 9), (4, 7), (5, 7)]]
        for bar, notes in zip(bars[:2], expected):
            self.assertEqual([[(n['string'], n['fret']) for n in beat['notes']] for beat in bar['beats']],
                             [[note] for note in notes])
            self.assertEqual([beat['duration'] for beat in bar['beats']], [.5, .5, 1, .5, .5, 1])
            self.assertFalse(bar['confirmed'])
            self.assertEqual(bar['status'], 'review')
        self.assertEqual([(n['string'], n['fret']) for n in bars[0]['beats'][0]['notes']], [(6, 1)])
        self.assertEqual([(n['string'], n['fret']) for n in bars[2]['beats'][0]['notes']], [(6, 1)])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)


if __name__ == '__main__':
    unittest.main()
