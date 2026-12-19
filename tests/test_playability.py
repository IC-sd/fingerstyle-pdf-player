from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import fitz
import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from recognizer import parse_page
from metadata import header_text
from continuations import short_tie
from optical import split_harmonic_groups


class PlayabilityTests(unittest.TestCase):
    def test_printed_beams_fix_mr_broken_heart_without_stretching(self):
        source=next(Path(r'D:\yingyong\吉他').glob('*Mr. Broken Heart*.pdf'),None)
        if source is None:self.skipTest('Local corpus unavailable')
        with fitz.open(source) as pdf: _,bars=parse_page(pdf[0],0,0,(4,4))
        self.assertEqual([b['duration'] for b in bars[0]['beats']],[.25]*16)
        # The main stem reader can now separate an asterisk before recovery.
        # In either route, every sixteenth must come from the printed score.
        self.assertTrue(all(b['denominator'] == 16 and b['rhythmEvidence']['state'] == 'inferred'
                            for b in bars[0]['beats']))
        self.assertFalse(bars[0]['confirmed'])
        self.assertEqual([(i,n['string']) for i,b in enumerate(bars[0]['beats']) for n in b['notes'] if n.get('dead')],[(4,5),(12,5)])

    def test_selected_rerecognition_uses_printed_beams_and_preserves_confirmed_notes(self):
        from omr import recognize_selection
        from contextlib import redirect_stdout
        from copy import deepcopy
        import io
        source=next(Path(r'D:\yingyong\吉他').glob('*Mr. Broken Heart*.pdf'),None)
        if source is None:self.skipTest('Local corpus unavailable')
        with fitz.open(source) as pdf: _,bars=parse_page(pdf[0],0,0,(4,4))
        bars[0]['beats'][0]['duration']=.5  # A stale draft to replace.
        bars[1]['confirmed']=True
        protected=deepcopy(bars[1])
        with redirect_stdout(io.StringIO()):
            result=recognize_selection(str(source),{'capo':4,'measures':bars},[bars[0]['id'],bars[1]['id']],'optical')
        self.assertEqual([b['duration'] for b in result['measures'][0]['beats']],[.25]*16)
        self.assertEqual(result['measures'][1],protected)
    def test_vector_blank_stems_follow_real_ties_in_both_directions(self):
        for key,number,count in [('Refrain',19,11),('The truth that you leave',1,8),('I+Really+Want',23,6)]:
            source=next(Path(r'D:\yingyong\吉他').glob('*'+key+'*.pdf'),None)
            if source is None:self.skipTest('Local corpus unavailable')
            with fitz.open(source) as pdf:
                bars=[]
                for index,page in enumerate(pdf):
                    _,found=parse_page(page,index,len(bars),(4,4));bars+=found
                    if len(bars)>=number:break
            bar=bars[number-1]
            self.assertEqual(sum(b['duration'] for b in bar['beats']),4,key)
            self.assertEqual(len(bar['beats']),count,key)
            self.assertTrue(any(n.get('inferredContinuation') and n.get('tie') for b in bar['beats'] for n in b['notes']),key)
    def test_house_small_slide_and_hammer_notes_are_graces_not_missing_beats(self):
        source=next(Path(r'D:\yingyong\吉他').glob('*I+Really+Want*.pdf'),None)
        if source is None:self.skipTest('Local corpus unavailable')
        bars=[]
        with fitz.open(source) as pdf:
            for i,page in enumerate(pdf):
                _,found=parse_page(page,i,len(bars),(4,4));bars+=found
                if len(bars)>=30:break
        for number,grace_notes in [(11,[(4,2)]),(19,[(1,4)]),(22,[(1,4),(2,2)]),(28,[(2,3)]),(30,[(1,0)])]:
            bar=bars[number-1]
            self.assertEqual([(n['string'],n['fret']) for b in bar['beats'] if b.get('grace') for n in b['notes']],grace_notes,number)
            self.assertEqual(sum(b['duration'] for b in bar['beats']),4,number)

    def test_missing_stem_on_normal_digits_is_not_misclassified_as_grace(self):
        from recognizer import mark_vector_graces
        make=lambda x,h:{'x':x,'duration':0 if x==10 else 1,'notes':[{'string':1,'fret':3,'bbox':[x,0,x+4,h]}]}
        for heights in [(7,7),(6,7)]:
            beats=[make(10,heights[0]),make(16,heights[1])]
            # Same size, or a small digit with no printed link, is insufficient.
            self.assertFalse(mark_vector_graces(beats,10,[],[]))
            self.assertFalse(beats[0].get('grace',False))
    def test_fireworks_tab_clef_is_not_an_empty_measure(self):
        source=next(Path(r'D:\yingyong\吉他').glob('*打上花火*.pdf'),None)
        if source is None:self.skipTest('Local corpus unavailable')
        with fitz.open(source) as pdf: _,bars=parse_page(pdf[4],4,0,(4,4))
        self.assertTrue(bars)
        self.assertTrue(all(m['beats'] for m in bars))
        self.assertEqual([m['index'] for m in bars],list(range(len(bars))))
    def test_adjacent_harmonic_tokens_remain_separate_notes(self):
        groups = [[{'char': c} for c in '0<12>3<15>'], [{'char': c} for c in '0<12>2']]
        self.assertEqual([''.join(g['char'] for g in group) for group in split_harmonic_groups(groups)], ['0<12>', '3<15>', '0<12>', '2'])
    def test_header_crop_recovers_tempo_even_if_whole_page_ocr_returns_other_words(self):
        page = SimpleNamespace(rect=fitz.Rect(0, 0, 500, 700), get_image_info=lambda: [{'bbox':[0,0,500,700]}])
        full = [{'text':'Standard tuning','bbox':[40,140,110,150]}]
        crop = full + [{'text':'J = 70','bbox':[55,156,100,167]}]
        with patch('text_ocr.read_words', side_effect=[full,crop]):
            self.assertIn('= 70', header_text(page,[{'ys':[200,210,220,230,240,250],'gap':10}]))

    def test_short_tie_requires_curvature_and_rejects_a_straight_line(self):
        previous={'string':2,'bbox':[35,65,41,75]}
        rows=[60,70,80,90,100,110]
        ink=np.zeros((160,150),np.uint8)
        cv2.line(ink,(44,65),(57,65),1,1)
        self.assertIsNone(short_tie(ink,previous,65,rows,10))
        ink[:]=0
        points=np.array([[44,68],[46,65],[49,63],[52,63],[55,65],[57,68]],np.int32)
        cv2.polylines(ink,[points],False,1,1)
        self.assertIsNotNone(short_tie(ink,previous,65,rows,10))

    def test_real_call_of_silence_opening_keeps_two_unnumbered_ties_and_the_small_grace(self):
        source=next(Path(r'D:\yingyong\吉他').glob('*Call+of+Silence*.pdf'),None)
        if source is None:self.skipTest('Local corpus unavailable')
        with fitz.open(source) as pdf: _,bars=parse_page(pdf[0],0,0,(4,4))
        first,second=bars[:2]
        self.assertEqual([b['duration'] for b in first['beats']],[.25]*9+[.5,.25,.25,.5,.25])
        self.assertEqual([(n['string'],n['fret']) for b in first['beats'] for n in b['notes'] if n.get('inferredContinuation')],[(2,0),(3,2)])
        grace=[b for b in second['beats'] if b.get('grace')]
        self.assertEqual(len(grace),1)
        self.assertEqual((grace[0]['duration'],grace[0]['notes'][0]['string'],grace[0]['notes'][0]['fret']),(0,1,7))
        self.assertEqual(sum(b['duration'] for b in second['beats']),4)
        self.assertTrue(all(b['status']=='review' and not b['confirmed'] for b in bars))


if __name__=='__main__':unittest.main()
