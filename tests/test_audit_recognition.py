"""Regressions for the independently annotated audit openings (A2/A3/A5)."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

import fitz
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from recognizer import note_tokens, parse_page, spans_of
from optical import read_glyph, separate_digit_staff
from symbols import outlined_quarter_rests


class VectorCharacterTests(unittest.TestCase):
    def test_vertical_chord_is_split_before_string_filtering_but_two_digit_fret_stays_whole(self):
        def char(value, x, baseline):
            return {'c': value, 'origin': (x, baseline), 'bbox': (x, baseline-5, x+4, baseline+3)}

        class Page:
            def get_text(self, mode, flags):
                self.mode = mode
                return {'blocks': [{'lines': [{'spans': [
                    {'size': 8, 'chars': [char('2', 50, 22), char('2', 50, 32)]},
                    {'size': 8, 'chars': [char('1', 80, 22), char('2', 84, 22)]},
                ]}]}]}

        page = Page()
        spans = spans_of(page)
        staff = {'ys': [10, 20, 30, 40, 50, 60], 'gap': 10, 'left': 0, 'right': 200}
        tokens = note_tokens(staff, spans)
        self.assertEqual(page.mode, 'rawdict')
        self.assertEqual([span['text'] for span in spans], ['2', '2', '12'])
        self.assertEqual([(token['string'], token['fret']) for token in tokens], [(2, 2), (3, 2), (2, 12)])

    def test_unsplittable_tall_numeric_span_between_strings_is_retained_as_unknown(self):
        staff = {'ys': [10, 20, 30, 40, 50, 60], 'gap': 10, 'left': 0, 'right': 200}
        tokens = note_tokens(staff, [{'text': '22', 'bbox': [50, 16, 55, 34]}])
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0]['raw'], '22')
        self.assertIsNone(tokens[0]['fret'])
        self.assertIn('unsupported', tokens[0])

    def test_rest_sized_filled_triangle_does_not_create_a_rest(self):
        with fitz.open() as pdf:
            page = pdf.new_page(width=200, height=150)
            shape = page.new_shape()
            shape.draw_polyline([(50, 40), (56, 49), (50, 58), (50, 40)])
            shape.finish(color=None, fill=(0, 0, 0), closePath=True)
            shape.commit()
            staff = {'ys': [20, 30, 40, 50, 60, 70], 'gap': 10, 'left': 0, 'right': 200}
            self.assertEqual(outlined_quarter_rests(page, staff, page.get_drawings()), [])


class AttachedStaffDigitTests(unittest.TestCase):
    # The connected component from the audited 2<14>: the short overhang on
    # row eight survives long-line removal and makes the digit look like x.
    MASK = np.array([[int(value) for value in row] for row in (
        '00011110000000', '00111111000000', '01111111100000',
        '01100001100000', '01000001110000', '00000001100000',
        '00000001100000', '00000011100000', '01111111111111',
        '00011110000000', '00111000000000', '01110000000000',
        '01110000000000', '11111111110000', '11111111110000',
    )], dtype=np.uint8)

    def test_short_staff_overhang_can_be_separated_from_complete_digit(self):
        self.assertEqual(read_glyph(self.MASK)[0], 'x')
        separated = separate_digit_staff(self.MASK, 18.36, 8)
        self.assertIsNotNone(separated)
        self.assertEqual(separated[2][0], '2')
        self.assertGreaterEqual(separated[2][1], .78)

    def test_same_overhang_off_string_row_is_not_removed(self):
        self.assertIsNone(separate_digit_staff(self.MASK, 18.36, 3))


class AuditedOpeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.references = json.loads((ROOT / 'test-results/overall-audit-2026-10-24/pdf-review/manual-reference.json').read_text(encoding='utf-8'))['cases']

    def check_opening(self, pattern, score_number):
        source = next(Path(r'D:\yingyong\吉他').glob(pattern), None)
        if source is None:
            self.skipTest('Local read-only PDF corpus unavailable')
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        with fitz.open(source) as pdf:
            bars = parse_page(pdf[0], 0, 0, (4, 4))[1]
        for reference in (case for case in self.references if case['score'] == score_number):
            bar = bars[reference['measure']-1]
            groups = [[[note['string'], note['fret']] for note in beat['notes']] for beat in bar['beats']]
            self.assertEqual(groups, reference['groups'])
            self.assertEqual([beat['duration'] for beat in bar['beats']], reference['durations'])
            offset = 0
            for beat in bar['beats']:
                self.assertEqual(beat['offset'], offset)
                offset += beat['duration']
            self.assertEqual(offset, 4)
            if 'harmonics' in reference:
                actual = [[note['string'], note['fret'], note['fret']+note['harmonic']['touch']]
                          for beat in bar['beats'] for note in beat['notes'] if note.get('harmonic')]
                self.assertEqual(actual, reference['harmonics'])
            self.assertFalse(bar['confirmed'])
            self.assertEqual(bar['status'], 'review')
            self.assertNotIn('未找到可识别的节奏符干', bar['issues'])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)

    def test_saye_leading_outline_rests_and_vertical_chord_match_original_reference(self):
        self.check_opening('撒野*.pdf', 24)

    def test_hanabi_all_eighth_groups_and_artificial_harmonics_match_original_reference(self):
        self.check_opening('*打上花火*.pdf', 17)


if __name__ == '__main__':
    unittest.main()
