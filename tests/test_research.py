"""Regression cases derived from the supplied 2026-10-16 research failures."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from recognizer import note_tokens, parse_page
from recognition_evidence import resolve_parentheses
from tuning import detect_tuning, STANDARD_TUNING


DROP_B = [61, 56, 52, 47, 42, 35]
STAFF = {'gap': 10, 'ys': [50, 60, 70, 80, 90, 100], 'left': 0, 'right': 300}


class TuningResearchTests(unittest.TestCase):
    def test_named_drop_b_and_sharp_names_keep_the_correct_octaves(self):
        for text, expected in [('Tuning: Drop B', DROP_B), ('Dropped B', DROP_B),
                               ('Tuning: Drop C#', [63, 58, 54, 49, 44, 37]),
                               ('Tuning: Drop C♯', [63, 58, 54, 49, 44, 37])]:
            with self.subTest(text=text):
                values, basis, issues = detect_tuning(text)
                self.assertEqual(values, expected)
                self.assertEqual(basis['state'], 'explicit')
                self.assertTrue(issues)  # Special tunings still require confirmation.

    def test_explicit_octaves_in_both_directions_are_preserved(self):
        for text in ['Tuning: B1 F#2 B2 E3 G#3 C#4', 'Tuning: C#4 G#3 E3 B2 F#2 B1']:
            with self.subTest(text=text):
                values, basis, _ = detect_tuning(text)
                self.assertEqual(values, DROP_B)
                self.assertEqual(basis['state'], 'explicit')

    def test_circled_string_numbers_disambiguate_order_but_do_not_invent_octave_evidence(self):
        text = 'Dropped B\n①=C#\n②=G#\n③=E\n④=B\n⑤=F#\n⑥=B'
        values, basis, issues = detect_tuning(text.replace('Dropped B\n', ''))
        self.assertEqual(values, DROP_B)
        self.assertEqual(basis['state'], 'inferred')
        self.assertIn('八度', basis['detail'])
        self.assertTrue(issues)
        self.assertEqual(detect_tuning(text)[0], DROP_B)

    def test_octaves_with_numbered_strings_are_read_exactly(self):
        text = '①=C#4 ②=G#3 ③=E3 ④=B2 ⑤=F#2 ⑥=B1'
        values, basis, _ = detect_tuning(text)
        self.assertEqual(values, DROP_B)
        self.assertEqual(basis['state'], 'explicit')

    def test_pitch_class_lists_in_both_directions_are_suggestions(self):
        for text in ['Tuning: B F♯ B E G♯ C♯', 'Tuning: C# G# E B F# B',
                     '调弦（高到低）: C# G# E B F# B', 'Tuning: (low to high) B F# B E G# C#']:
            with self.subTest(text=text):
                values, basis, issues = detect_tuning(text)
                self.assertEqual(values, DROP_B)
                self.assertEqual(basis['state'], 'inferred')
                self.assertTrue(issues)

    def test_unknown_incomplete_conflicting_or_nonmonotonic_metadata_is_not_confirmed(self):
        for text in ['', 'Tuning: Mystery', '①=C#4\n②=G#3',
                     'Standard tuning\nTuning: Drop B',
                     'Tuning: E4 B3 G3 D3 A2 E2\n①=C#4 ②=G#3 ③=E3 ④=B2 ⑤=F#2 ⑥=B1',
                     'Tuning: C#4 E3 G#3 B2 F#2 B1']:
            with self.subTest(text=text):
                values, basis, issues = detect_tuning(text)
                self.assertEqual(values, STANDARD_TUNING)
                self.assertEqual(basis['state'], 'missing')
                self.assertTrue(issues)

    def test_standard_name_is_explicit_but_unlabelled_list_still_needs_confirmation(self):
        self.assertEqual(detect_tuning('Standard Tuning')[2], [])
        values, basis, issues = detect_tuning('Tuning: E A D G B E')
        self.assertEqual(values, STANDARD_TUNING)
        self.assertEqual(basis['state'], 'inferred')
        self.assertTrue(issues)


class NotationResearchTests(unittest.TestCase):
    def span(self, text, x):
        return {'text': text, 'bbox': [x - 4, 45, x + 4, 55]}

    def test_out_of_range_digit_runs_keep_raw_text_and_location(self):
        spans = [self.span(text, x) for text, x in [('30', 50), ('1012', 100), ('(30)', 150), ('4', 200)]]
        result = note_tokens(STAFF, spans)
        self.assertEqual([t['raw'] for t in result], ['30', '1012', '(30)', '4'])
        self.assertEqual([t['fret'] for t in result], [None, None, None, 4])
        self.assertEqual(result[0]['bbox'], spans[0]['bbox'])
        self.assertTrue(all(t.get('unsupported') for t in result[:3]))

    def test_parentheses_alone_do_not_set_tie(self):
        token = note_tokens(STAFF, [self.span('(4)', 100)])[0]
        self.assertTrue(token['parenthesized'])
        self.assertNotIn('tie', token)

    def bars(self, frets=(4, 4), rest=False):
        bars = []
        for i, fret in enumerate(frets):
            note = {k: v for k, v in note_tokens(STAFF, [self.span(f'({fret})' if i else str(fret), 50 + i * 50)])[0].items() if k != 'x'}
            beats = [{'offset': 0, 'duration': 1, 'notes': [note]}]
            if rest and i == 0: beats.append({'offset': 1, 'duration': 1, 'notes': []})
            bars.append({'staff': 0, 'beats': beats, 'issues': [], 'status': 'ready'})
        return bars

    def arc(self):
        return [{'items': [('c', fitz.Point(54, 53), fitz.Point(62, 60), fitz.Point(88, 60), fitz.Point(96, 53))]}]

    def test_same_string_same_fret_and_arc_resolve_across_bar_boundary(self):
        bars = self.bars()
        resolve_parentheses(bars, [STAFF], self.arc())
        note = bars[1]['beats'][0]['notes'][0]
        self.assertTrue(note['tie'])
        self.assertEqual(note['linkEvidence']['state'], 'explicit')
        self.assertEqual(bars[1]['status'], 'ready')

    def test_missing_arc_different_fret_or_intervening_rest_remain_unresolved(self):
        for bars, drawings in [(self.bars(), []), (self.bars((3, 4)), self.arc()), (self.bars(rest=True), self.arc())]:
            resolve_parentheses(bars, [STAFF], drawings)
            note = bars[1]['beats'][0]['notes'][0]
            self.assertNotIn('tie', note)
            self.assertEqual(bars[1]['status'], 'review')
            self.assertEqual(bars[1]['unresolved'][0]['raw'], '(4)')

    def parse(self, texts, rhythms):
        spans = [self.span(t, 50 + i * 50) for i, t in enumerate(texts)]
        spans.append({'text': '\ue06d', 'bbox': [2, 30, 8, 40]})
        page = SimpleNamespace(rect=SimpleNamespace(width=300, height=200))
        with patch('recognizer.spans_of', return_value=spans), patch('recognizer.detect_staffs', return_value=[STAFF]), \
             patch('recognizer.rhythm_for', side_effect=rhythms), patch('navigation.apply_navigation'), \
             patch('printed_rhythm.recover_page'):  # Isolate vector extraction; this fixture has no rendered ink.
            page.get_drawings = lambda: []
            return parse_page(page, 0, 0, (4, 4))[1][0]

    def test_full_beat_total_does_not_hide_invalid_frets_or_parentheses(self):
        bar = self.parse(['4', '30', '1012', '(4)'], [({'duration': 1, 'denominator': 4, 'dotted': False}, None)] * 4)
        self.assertEqual(sum(b['duration'] for b in bar['beats']), 4)
        self.assertEqual(bar['status'], 'review')
        self.assertEqual([u['raw'] for u in bar['unresolved']], ['30', '1012', '(4)'])

    def test_partial_rhythm_is_preserved_and_missing_duration_is_never_filled_from_spacing(self):
        known = ({'duration': 1, 'denominator': 4, 'dotted': False}, None)
        bar = self.parse(['0', '3', '5', '7'], [known, (None, '未找到可识别的节奏符干'), known, known])
        self.assertEqual([b['duration'] for b in bar['beats']], [1, 0, 1, 1])
        self.assertEqual(bar['evidence']['rhythm']['state'], 'missing')
        self.assertEqual(bar['status'], 'review')

    def test_optical_parentheses_and_invalid_digit_groups_retain_candidates(self):
        import numpy as np
        from optical import line_notes
        for text in ['(4)', '30']:
            ink = np.zeros((180, 300), np.uint8)
            for i in range(len(text)): ink[46:54, 80 + i * 5:84 + i * 5] = 1
            with patch('optical.read_glyph', side_effect=[(c, .95, .4) for c in text]):
                notes, issues, unresolved = line_notes(ink, STAFF['ys'], 10, 30, 280)
            self.assertTrue(issues)
            self.assertEqual(unresolved[0]['raw'], text)
            self.assertEqual(unresolved[0]['bbox'][0], 80)
            if text == '(4)':
                self.assertEqual(notes[0]['fret'], 4)
                self.assertNotIn('tie', notes[0])
            else:
                self.assertEqual(notes, [])


if __name__ == '__main__': unittest.main()
