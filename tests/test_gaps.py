"""Scanning, scale disagreements and page-edge tie regression cases."""
from copy import deepcopy
from contextlib import redirect_stdout
import io
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import cv2
import fitz
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from links import raster_arc, resolve_document_links
from metadata import detect_capo, header_text, words_to_lines
from multiscale import reconcile
from omr import recognize_selection
from raster import detect_layout
from recognizer import parse_page
from tuning import detect_tuning


class ScanningGapTests(unittest.TestCase):
    def test_thick_scan_rows_are_judged_relative_to_string_spacing(self):
        image = np.full((500, 800), 255, np.uint8)
        for y in range(100, 226, 25): image[y:y + 7, 60:741] = 0
        for x in [60, 400, 740]: image[100:233, x:x + 2] = 0
        pix = SimpleNamespace(width=800, height=500, samples=image.tobytes())
        page = SimpleNamespace(rotation=0, rect=fitz.Rect(0, 0, 800 * 72 / 200, 500 * 72 / 200), get_pixmap=lambda **_: pix)
        staffs = detect_layout(page)
        self.assertEqual(len(staffs), 1)
        self.assertEqual(len(staffs[0]['boundaries']) - 1, 2)

    def test_real_low_resolution_parenthesis_sample_recovers_layout_and_does_not_invent_rhythm(self):
        source = Path.home() / 'Desktop/识谱调音播放-研究资料-20261016/tab-pdf-research/samples/touching-ties-1000.png'
        if not source.exists(): self.skipTest('Local research sample unavailable')
        with fitz.open(source) as pdf:
            _, bars = parse_page(pdf[0], 0, 0, (4, 4))
            resolve_document_links({'capo': 0, 'measures': bars}, pdf)
        self.assertEqual(len(bars), 8)
        self.assertEqual(bars[0]['beats'][0]['notes'][0]['fret'], 1)  # No TAB clef: keep the early fret.
        last = bars[3]['beats'][-1]['notes'][0]
        self.assertEqual((last['string'], last['fret']), (3, 4))
        self.assertNotEqual(last['fret'], 14)
        self.assertTrue(all(m['status'] == 'review' and not m['confirmed'] for m in bars))
        self.assertTrue(all(b['duration'] == 0 for m in bars for b in m['beats']))
        self.assertTrue(all(len(m['scaleCheck']['scales']) >= 2 for m in bars))

    def bar(self, fret=4, duration=1):
        return {'bbox': [0, 0, 100, 100], 'beats': [{'duration': duration, 'denominator': 4, 'dotted': False, 'notes': [{'string': 3, 'fret': fret}]}],
                'status': 'review', 'confirmed': False, 'issues': [], 'unresolved': []}

    def test_clipped_harmonic_needs_the_same_string_digits_position_and_time(self):
        first = self.bar()
        first['staffGeometry'] = {'lines': [10,20,30,40,50,60]}
        first['beats'][0]['x'] = 20
        other = deepcopy(first)
        first['unresolved'].append(dict(raw='0<12', string=1, bbox=[18,6,41,14]))
        harmonic = dict(string=1, fret=0, raw='0<12>', bbox=[18,6,46,14],
                        harmonic=dict(type='artificial',touch=12))
        other['beats'][0]['notes'].append(harmonic)
        for changed, shifted, expected in [({}, {}, True), ({'raw':'0<19>'}, {}, False),
                                           ({'string':2}, {}, False), ({}, {'x':30}, False),
                                           ({}, {'duration':.5}, False)]:
            candidate = deepcopy(other)
            candidate['beats'][0]['notes'][-1].update(changed)
            candidate['beats'][0].update(shifted)
            result = reconcile([deepcopy(first), candidate], [3,4])
            notes = result['beats'][0]['notes']
            self.assertEqual(notes, first['beats'][0]['notes'] + ([harmonic] if expected else []))
            self.assertFalse(result['confirmed'])
            self.assertFalse(result['scaleCheck']['agreement'])

    def test_native_pixels_are_not_overruled_by_two_matching_upsampling_errors(self):
        result = reconcile([self.bar(4), self.bar(0), self.bar(0)], [1.333, 2, 3], preserve_primary=True)
        self.assertEqual(result['beats'][0]['notes'][0]['fret'], 4)
        self.assertFalse(result['scaleCheck']['agreement'])
        self.assertTrue(result['unresolved'])

    def test_rhythm_disagreement_does_not_replace_partially_read_original_timing(self):
        result = reconcile([self.bar(4, 1), self.bar(7, .5), self.bar(7, .5)], [3, 2, 4])
        self.assertEqual(result['beats'][0]['duration'], 1)
        self.assertEqual(result['beats'][0]['notes'][0]['fret'], 4)
        self.assertFalse(result['confirmed'])

    def test_harmonic_and_rhythm_notation_differences_are_visible_in_candidates(self):
        first, second = self.bar(), self.bar()
        first['beats'][0]['notes'][0]['harmonic'] = {'type': 'artificial', 'touch': 12}
        second['beats'][0]['notes'][0]['harmonic'] = {'type': 'artificial', 'touch': 14}
        result = reconcile([first, second], [3, 2])
        self.assertFalse(result['scaleCheck']['agreement'])
        candidates = result['scaleCheck']['alternatives']
        self.assertEqual(len(candidates), 2)
        self.assertIn('人工泛音触点12', candidates[0])
        self.assertIn('人工泛音触点14', candidates[1])
        self.assertIn('1拍[4]', candidates[0])

    def test_switching_to_model_draft_removes_stale_optical_candidates(self):
        from PIL import Image
        image = io.BytesIO()
        Image.new('L', (400, 220), 255).save(image, format='PNG')
        page = SimpleNamespace(rect=fitz.Rect(0, 0, 400, 220),
                               get_pixmap=lambda **_: SimpleNamespace(tobytes=lambda _: image.getvalue()))
        measure = {**self.bar(), 'id': 'm0', 'page': 0, 'staff': 0, 'meter': [4, 4],
                   'source': 'optical', 'scaleCheck': {'agreement': False, 'alternatives': ['旧候选']}}
        staff = {'ys': [50 + i * 10 for i in range(6)], 'gap': 10, 'left': 40, 'right': 360}
        with patch('omr.fitz.open') as opened, patch('omr.detect_layout', return_value=[staff]), \
                patch('neural.TabModel') as model, patch('links.resolve_document_links'), redirect_stdout(io.StringIO()):
            opened.return_value.__enter__.return_value = [page]
            model.return_value.read.return_value = {'complete': True, 'tokens': ['BAR', 'BEAT', 'DUR_1', 'N_S4_F7', 'END_BAR']}
            result = recognize_selection('unused', {'measures': [measure]}, ['m0'], 'neural')
        updated = result['measures'][0]
        self.assertEqual(updated['source'], 'neural')
        self.assertEqual(updated['beats'][0]['notes'][0]['fret'], 7)
        self.assertEqual(updated['beats'][0]['duration'], 4)
        self.assertNotIn('scaleCheck', updated)
        self.assertEqual(updated['status'], 'review')
        self.assertFalse(updated['confirmed'])


class LinkGapTests(unittest.TestCase):
    def geometry(self, top=50):
        return {'lines': [top + i * 10 for i in range(6)], 'left': 40, 'right': 360}

    def note(self, x, y, parent=False):
        return {'string': 3, 'fret': 4, 'bbox': [x - 4, y - 5, x + 4, y + 5], 'raw': '(4)' if parent else '4', 'parenthesized': parent}

    def measure(self, index, x, top, page=0, source='vector'):
        note = self.note(x, top + 20, bool(index))
        detail = '括号音需核对'
        return {'id': f'm{index}', 'page': page, 'staff': index if page == 0 else 0, 'meter': [4, 4], 'source': source,
                'confirmed': False, 'status': 'review', 'staffGeometry': self.geometry(top),
                'beats': [{'offset': 0, 'duration': 4, 'denominator': 1, 'notes': [note]}],
                'issues': [detail] if index else [], 'unresolved': [{'raw': '(4)', 'string': 3, 'bbox': note['bbox'], 'detail': detail, 'category': 'link'}] if index else []}

    def page(self, drawings):
        return SimpleNamespace(rect=fitz.Rect(0, 0, 400, 240), get_drawings=lambda: drawings,
                               get_pixmap=lambda **_: SimpleNamespace(width=400, height=240, samples=bytes([255]) * 96000))

    def arcs(self, incoming_top):
        outgoing = {'items': [('c', fitz.Point(346, 74), fitz.Point(350, 68), fitz.Point(354, 66), fitz.Point(359, 66))]}
        incoming = {'items': [('c', fitz.Point(42, incoming_top + 16), fitz.Point(49, incoming_top + 12), fitz.Point(63, incoming_top + 12), fitz.Point(70, incoming_top + 20))]}
        return outgoing, incoming

    def test_vector_paired_half_arcs_resolve_across_staffs_and_pages(self):
        for cross_page in [False, True]:
            with self.subTest(cross_page=cross_page):
                top = 50 if cross_page else 140
                first, second = self.measure(0, 342, 50), self.measure(1, 74, top, int(cross_page))
                out, inc = self.arcs(top)
                pdf = [self.page([out]), self.page([inc])] if cross_page else [self.page([out, inc])]
                resolve_document_links({'capo': 0, 'measures': [first, second]}, pdf)
                self.assertTrue(second['beats'][0]['notes'][0]['tie'])
                self.assertEqual(second['unresolved'], [])
                self.assertEqual(second['status'], 'ready')

    def test_one_half_arc_pitch_change_or_capo_change_cannot_establish_tie(self):
        for mode in ['missing-incoming', 'pitch', 'capo', 'confirmed']:
            first, second = self.measure(0, 342, 50), self.measure(1, 74, 140)
            out, inc = self.arcs(140)
            if mode == 'pitch': second['beats'][0]['notes'][0]['fret'] = 5
            if mode == 'capo': second['capo'] = 2
            if mode == 'confirmed': second['confirmed'] = True
            resolve_document_links({'capo': 0, 'measures': [first, second]}, [self.page([out] if mode == 'missing-incoming' else [out, inc])])
            self.assertNotIn('tie', second['beats'][0]['notes'][0])
            self.assertTrue(second['unresolved'])

    def ink(self):
        ink = np.zeros((230, 400), np.uint8)
        for y in self.geometry()['lines']: ink[y, 40:361] = 1
        return ink

    def test_raster_arc_rejects_staff_lines_and_straight_beams(self):
        ink = self.ink(); a, b = self.note(80, 70), self.note(140, 70)
        self.assertFalse(raster_arc(ink, 1, a, b, self.geometry()))
        ink[65, 80:141] = 1
        self.assertFalse(raster_arc(ink, 1, a, b, self.geometry()))

    def test_raster_same_string_curve_is_retained_as_unconfirmed_tie(self):
        ink = self.ink(); a, b = self.note(80, 70), self.note(140, 70)
        xs = np.linspace(80, 140, 100); t = (xs - 80) / 60
        points = np.stack([xs, 70 - 5 * 4 * t * (1 - t)], axis=1).round().astype(np.int32)
        cv2.polylines(ink, [points], False, 1, 1)
        self.assertTrue(raster_arc(ink, 1, a, b, self.geometry()))
        measure = self.measure(0, 80, 50, source='optical')
        measure['beats'] = [{'offset': 0, 'duration': 2, 'notes': [a]}, {'offset': 2, 'duration': 2, 'notes': [b]}]
        fake = SimpleNamespace(get=lambda _: {'ink': ink, 'scale': 1, 'drawings': []})
        with patch('links.PageEvidence', return_value=fake): resolve_document_links({'capo': 0, 'measures': [measure]}, [None])
        self.assertTrue(b['tie'])
        self.assertFalse(measure['confirmed'])
        self.assertEqual(measure['status'], 'review')

    def test_raster_staff_wrap_requires_both_half_curves(self):
        first, second = self.measure(0, 342, 50, source='optical'), self.measure(1, 74, 140, source='optical')
        ink = np.zeros((230, 400), np.uint8)
        for y in self.geometry()['lines'] + self.geometry(140)['lines']: ink[y, 40:361] = 1
        t = np.linspace(0, 1, 80)
        outgoing = np.stack([342 + 17 * t, 70 - 7 * np.sin(t * np.pi / 2)], axis=1).round().astype(np.int32)
        incoming = np.stack([40 + 34 * t, 160 - 7 * np.cos(t * np.pi / 2)], axis=1).round().astype(np.int32)
        cv2.polylines(ink, [outgoing, incoming], False, 1, 1)
        fake = SimpleNamespace(get=lambda _: {'ink': ink, 'scale': 1, 'drawings': []})
        with patch('links.PageEvidence', return_value=fake): resolve_document_links({'capo': 0, 'measures': [first, second]}, [None])
        self.assertTrue(second['beats'][0]['notes'][0]['tie'])
        self.assertFalse(second['confirmed'])
        self.assertEqual(second['beats'][0]['notes'][0]['linkEvidence']['state'], 'inferred')


class MetadataGapTests(unittest.TestCase):
    def test_roman_capo_is_kept_as_a_suggestion_instead_of_zero_fret(self):
        for text, expected in [('Capo. fret I', 1), ('Capo fret IV', 4), ('Capo fret IX', 9), ('Capo fret l', 1)]:
            value, match, roman = detect_capo(text)
            self.assertEqual(value, expected)
            self.assertTrue(roman)
        self.assertEqual(detect_capo('Capo fret 4')[0], 4)
        self.assertFalse(detect_capo('Capo fret 4')[2])

    def words(self):
        pitches = ['C#4', 'G#3', 'E3', 'B2', 'F#2', 'B1']
        return [item for i, pitch in enumerate(pitches) for item in [
            {'text': '①②③④⑤⑥'[i], 'bbox': [10, 20 + i * 14, 18, 30 + i * 14]},
            {'text': pitch, 'bbox': [25, 20 + i * 14, 48, 30 + i * 14]}]]

    def test_circled_strings_are_paired_spatially_even_if_ocr_omits_equal_sign(self):
        text = words_to_lines(self.words())
        values, basis, _ = detect_tuning(text)
        self.assertEqual(values, [61, 56, 52, 47, 42, 35])
        self.assertEqual(basis['state'], 'explicit')

    def test_image_header_is_read_even_when_pdf_also_has_native_text(self):
        page = SimpleNamespace(rect=fitz.Rect(0, 0, 500, 700), get_image_info=lambda: [{'bbox': [0, 0, 500, 200]}])
        staff = {'ys': [250, 260, 270, 280, 290, 300], 'gap': 10}
        with patch('text_ocr.read_words', return_value=self.words()) as reader:
            text = header_text(page, [staff])
        self.assertEqual(reader.call_count, 2)
        self.assertEqual(reader.call_args_list[0].args, (page,))
        self.assertIn('clip', reader.call_args_list[1].kwargs)
        self.assertEqual(detect_tuning(text)[0], [61, 56, 52, 47, 42, 35])

    def test_bare_numbers_do_not_invent_string_labels(self):
        words = deepcopy(self.words())
        for word in words[::2]: word['text'] = str('①②③④⑤⑥'.index(word['text']) + 1)
        values, basis, issues = detect_tuning(words_to_lines(words))
        self.assertEqual(basis['state'], 'missing')
        self.assertTrue(issues)


if __name__ == '__main__': unittest.main()
