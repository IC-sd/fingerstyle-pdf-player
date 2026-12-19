"""AH labels require local artificial-touch evidence, not a harmonic-only bar."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from recognizer import artificial_harmonic_issue, note_tokens, parse_page


def label(x=100, text='AH'):
    return {'text': text, 'bbox': [x-7, 20, x+7, 30]}


def note(string=3, fret=2, harmonic=None):
    result = {'string': string, 'fret': fret, 'bbox': [98, 68, 102, 72]}
    if harmonic is not None:
        result['harmonic'] = harmonic
    return result


def artificial(touch=12):
    return note(harmonic={'type': 'artificial', 'touch': touch})


class HarmonicWarningTests(unittest.TestCase):
    def test_local_artificial_harmonic_with_ordinary_chords_does_not_warn_or_change_notes(self):
        beats = [{'x': 40, 'notes': [note(5, 1), note(1, 2)]},
                 {'x': 100, 'notes': [artificial(), note(5, 1)]},
                 {'x': 160, 'notes': [note(1, 0)]}]
        before = deepcopy(beats)
        for text in ('AH', 'A.H.'):
            with self.subTest(text=text):
                self.assertIsNone(artificial_harmonic_issue(label(text=text), beats, 10))
        self.assertEqual(beats, before)

    def test_harmonic_in_another_column_cannot_satisfy_the_mark(self):
        beats = [{'x': 100, 'notes': [note()]}, {'x': 160, 'notes': [artificial()]}]
        issue = artificial_harmonic_issue(label(), beats, 10)
        self.assertEqual(issue['raw'], 'AH')
        self.assertEqual(issue['bbox'], label()['bbox'])
        self.assertEqual(issue['category'], 'harmonic')
        self.assertIn('未恢复', issue['detail'])

    def test_unmatched_rest_and_equally_close_columns_keep_the_annotation_position(self):
        for beats in [[{'x': 150, 'notes': [artificial()]}],
                      [{'x': 100, 'notes': []}, {'x': 150, 'notes': [artificial()]}],
                      [{'x': 100, 'notes': []}, {'x': 108, 'notes': [artificial()]}],
                      [{'x': 90, 'notes': [artificial()]}, {'x': 110, 'notes': [note()]}], []]:
            with self.subTest(beats=beats):
                self.assertEqual(artificial_harmonic_issue(label(), beats, 10)['bbox'], label()['bbox'])

    def test_natural_harmonics_and_invalid_artificial_touches_do_not_satisfy_ah(self):
        for harmonic in [{'type': 'natural', 'touch': 12}, {'type': 'tap', 'touch': 12},
                         {'type': 'artificial'}, {'type': 'artificial', 'touch': None},
                         {'type': 'artificial', 'touch': float('nan')},
                         {'type': 'artificial', 'touch': float('inf')},
                         {'type': 'artificial', 'touch': 1}, {'type': 'artificial', 'touch': 25}]:
            with self.subTest(harmonic=harmonic):
                self.assertIsNotNone(artificial_harmonic_issue(label(), [{'x': 100, 'notes': [note(harmonic=harmonic)]}], 10))

    def test_a_second_unread_harmonic_in_the_target_chord_keeps_the_warning(self):
        beats = [{'x': 100, 'notes': [artificial()]}]
        pending = [{'raw': '3<', 'bbox': [98, 70, 103, 74], 'detail': '数字标记不完整'}]
        self.assertIsNotNone(artificial_harmonic_issue(label(), beats, 10, pending))
        # A separate unresolved symbol is not evidence that this AH failed.
        remote = [{**pending[0], 'bbox': [180, 70, 185, 74]}]
        self.assertIsNone(artificial_harmonic_issue(label(), beats, 10, remote))

    def test_absolute_touch_is_still_converted_to_the_relative_artificial_interval(self):
        staff = {'gap': 10, 'ys': [50, 60, 70, 80, 90, 100], 'left': 0, 'right': 300}
        tokens = note_tokens(staff, [{'text': '2<14>', 'bbox': [97, 65, 110, 75]}])
        self.assertEqual(tokens[0]['string'], 3)
        self.assertEqual(tokens[0]['fret'], 2)
        self.assertEqual(tokens[0]['harmonic'], {'type': 'artificial', 'touch': 12})

    def test_real_farewell_harmonic_removes_only_the_false_warning(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*诀别书*.pdf'), None)
        if source is None:
            self.skipTest('Local read-only score corpus unavailable')
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        fixture = json.loads((ROOT / 'test-results/overall-audit-2026-10-29/recognition/manual-reference.json').read_text(encoding='utf8'))
        expected = next(case for case in fixture['cases'] if case['fileName'] == source.name and case['measure'] == 10)
        with fitz.open(source) as pdf:
            bar = parse_page(pdf[0], 0, 0, (4, 4))[1][9]
        groups = [sorted([[n['string'], n['fret']] for n in b['notes']]) for b in bar['beats']]
        self.assertEqual(groups, [sorted(group) for group in expected['groups']])
        self.assertEqual([b['duration'] for b in bar['beats']], expected['durations'])
        harmonics = [[n['string'], n['fret'], n['fret'] + n['harmonic']['touch']]
                     for b in bar['beats'] for n in b['notes'] if n.get('harmonic')]
        self.assertEqual(harmonics, expected['harmonics'])
        self.assertNotIn('人工泛音触点未恢复，请核对', bar['issues'])
        self.assertFalse(any(item.get('category') == 'harmonic' for item in bar['unresolved']))
        self.assertIn('谱面音乐符号以轮廓保存，节奏与技巧需对照确认', bar['issues'])
        self.assertEqual(bar['status'], 'review')
        self.assertFalse(bar['confirmed'])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)

    def test_tied_artificial_harmonic_resolves_before_whole_bar_hold_validation(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*House*.pdf'), None)
        if source is None:
            self.skipTest('Local read-only score corpus unavailable')
        from links import resolve_document_links
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        with fitz.open(source) as pdf:
            bars = parse_page(pdf[2], 2, 45, (4, 4))[1]
            resolve_document_links({'measures': bars, 'capo': 4}, pdf)
        held = next(bar for bar in bars if bar['number'] == 52)
        self.assertEqual([beat['duration'] for beat in held['beats']], [4])
        self.assertTrue(all(note.get('tie') for note in held['beats'][0]['notes']))
        harmonic = next(note for note in held['beats'][0]['notes'] if note['string'] == 2)
        self.assertEqual(harmonic['harmonic'], {'type': 'artificial', 'touch': 12})
        self.assertFalse(any(item.get('category') == 'harmonic' for item in held['unresolved']))
        self.assertNotIn('人工泛音触点未恢复，请核对', held['issues'])
        self.assertFalse(held['confirmed'])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)

    def test_real_mark_keeps_review_and_location_when_the_local_touch_cannot_be_decoded(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*诀别书*.pdf'), None)
        if source is None:
            self.skipTest('Local read-only score corpus unavailable')
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        def unread_touch(staff, spans, early_stems=()):
            tokens = note_tokens(staff, spans, early_stems)
            for token in tokens:
                if token.get('raw') == '2<14>':
                    token['harmonic']['touch'] = None
            return tokens
        with fitz.open(source) as pdf, patch('recognizer.note_tokens', side_effect=unread_touch):
            bar = parse_page(pdf[0], 0, 0, (4, 4))[1][9]
        mark = next(item for item in bar['unresolved'] if item.get('category') == 'harmonic')
        self.assertEqual(mark['raw'], 'AH')
        self.assertEqual(mark['bbox'], [1682.33203125, 2826.06201171875, 1759.3560791015625, 2885.10205078125])
        self.assertIn('人工泛音触点未恢复，请核对', bar['issues'])
        self.assertEqual(bar['evidence']['pitch']['state'], 'inferred')
        self.assertEqual(bar['status'], 'review')
        self.assertFalse(bar['confirmed'])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)


if __name__ == '__main__':
    unittest.main()
