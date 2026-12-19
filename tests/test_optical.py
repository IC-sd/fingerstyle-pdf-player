from pathlib import Path
import sys
import tempfile
import unittest
import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from recognizer import recognize
from tokens import decode_tokens


class OpticalTests(unittest.TestCase):
    def test_preceding_tab_staff_cannot_be_mistaken_for_five_line_rhythm(self):
        import numpy as np
        from joint import standard_staff
        ink=np.zeros((280,220),np.uint8)
        for y in range(40,91,10): ink[y,10:210]=1
        self.assertIsNone(standard_staff(ink,[210,220,230,240,250,260],10,10,210))

    def test_shared_chord_stem_is_not_misread_as_opposite_voices(self):
        import cv2
        import numpy as np
        from joint import head_events
        ink=np.zeros((150,120),np.uint8)
        for y in (50,80): cv2.ellipse(ink,(40,y),(6,4),-20,0,360,1,-1)
        cv2.line(ink,(46,20),(46,80),1,1)
        cv2.line(ink,(46,20),(75,20),1,3)
        heads=head_events(ink,[40,50,60,70,80],10,20,100)
        self.assertEqual(len(heads),2)
        self.assertEqual([h['direction'] for h in heads],[-1,-1])
        self.assertEqual([h['duration'] for h in heads],[.5,.5])

    def test_opposite_stems_keep_independent_rhythm_without_filling_missing_rests(self):
        from joint import align_events
        heads=[{'x':10,'y':10,'direction':-1,'denominator':8,'duration':.5,'dots':0,'dotted':False},
               {'x':10,'y':30,'direction':1,'denominator':4,'duration':1,'dots':0,'dotted':False}]
        notes=[{'x':10,'string':1,'fret':3},{'x':10,'string':6,'fret':3}]
        voices,issues=align_events(heads,[],[notes],5)
        self.assertEqual([v[0]['duration'] for v in voices],[.5,1])
        self.assertEqual([v[0]['notes'][0]['string'] for v in voices],[1,6])
        self.assertFalse(issues)
        voices,issues=align_events(heads,[],[notes+[{'x':10,'string':3,'fret':0}]],5)
        self.assertEqual(len(voices),1)
        self.assertEqual(voices[0][0]['duration'],0)

    def test_real_dotted_image_rhythm_matches_visual_reference(self):
        source=next(Path(r'D:\yingyong\吉他').glob('*Amnesia*pdf'),None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        from raster import detect_layout,locate_measures
        from optical import recognize_system
        with fitz.open(source) as pdf:
            bars=[m for m in locate_measures(pdf[0],0,0,(4,4)) if m['staff']==0]
            bar=recognize_system(pdf[0],detect_layout(pdf[0])[0],bars)[0]
        self.assertEqual([b['duration'] for b in bar['beats']],[.75,.25,.5,.5,.5,.25,.25,.5,.5])
        self.assertFalse(bar['confirmed'])

    def test_joint_standard_and_tab_first_bar_includes_both_rests(self):
        source=next(Path(r'D:\yingyong\吉他').glob('*拼凑*pdf'),None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        from raster import detect_layout,locate_measures
        from optical import recognize_system
        with fitz.open(source) as pdf:
            bars=[m for m in locate_measures(pdf[0],0,0,(4,4)) if m['staff']==0]
            bar=recognize_system(pdf[0],detect_layout(pdf[0])[0],bars)[0]
        self.assertEqual(bar['rhythmSource'],'joint')
        self.assertEqual([b['duration'] for b in bar['beats']],[1,.5,.5,.5,.5,.5,.5])
        self.assertEqual([b['notes'] for b in bar['beats'][:2]],[[],[]])
        self.assertEqual([(b['notes'][0]['string'],b['notes'][0]['fret']) for b in bar['beats'][2:]],[(4,0),(4,0),(4,2),(3,0),(3,2)])

    def test_real_image_artificial_harmonics_match_visual_reference(self):
        source = next(Path(r'D:\yingyong\吉他').glob('*Flower*pdf'), None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        from raster import detect_layout, locate_measures
        from optical import recognize_system
        with fitz.open(source) as pdf:
            measures = [m for m in locate_measures(pdf[0], 0, 0, (4, 4)) if m['staff'] == 0]
            bar = recognize_system(pdf[0], detect_layout(pdf[0])[0], measures)[0]
        self.assertEqual([b['duration'] for b in bar['beats']], [.5] * 8)
        melody = [b['notes'][0] for b in bar['beats']]
        self.assertEqual([(n['string'], n['fret']) for n in melody], [(2, 0), (3, 2), (1, 0), (3, 2), (2, 0), (3, 2), (4, 2), (3, 2)])
        self.assertTrue(all(n['harmonic'] == {'type': 'artificial', 'touch': 12} for n in melody))
        self.assertEqual((bar['beats'][0]['notes'][1]['string'], bar['beats'][0]['notes'][1]['fret']), (5, 3))

    def test_rasterized_reference_recovers_strings_frets_and_rhythm(self):
        source = next(Path(r'D:\yingyong\吉他').glob('晴天*.pdf'), None)
        if not source: self.skipTest('Local PDF corpus unavailable')
        directory = Path(__file__).resolve().parents[1] / 'test-results'
        directory.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as folder:
            with fitz.open(source) as original, fitz.open() as raster:
                pix = original[0].get_pixmap(matrix=fitz.Matrix(2, 2))
                raster.new_page(width=original[0].rect.width, height=original[0].rect.height).insert_image(original[0].rect, stream=pix.tobytes('png'))
                target = str(Path(folder) / 'reference-raster.pdf')
                raster.save(target)
            document = recognize(target)
        refs = [[(4, 2), (3, 0), (2, 3), (3, 0)], [(5, 3), (4, 0), (4, 2), (2, 3), (3, 0)], [(6, 3), (4, 0), (2, 3), (3, 0)]]
        durations = [[1, 1, 1, 1], [1, .5, .5, 1, 1], [1, 1, 1, 1]]
        for bar, notes, rhythm in zip(document['measures'], refs, durations):
            self.assertEqual([[(n['string'], n['fret']) for n in b['notes']] for b in bar['beats']], [[n] for n in notes])
            self.assertEqual([b['duration'] for b in bar['beats']], rhythm)
            self.assertFalse(bar['confirmed'])
            self.assertEqual(bar['status'], 'review')

    def test_model_tokens_use_bottom_numbered_strings_and_preserve_tuplets_harmonics(self):
        tokens = 'TS_4_4 BAR BEAT DUR_8 TUPLET_3_2 N_S6_F12 NTECH_HARMONIC_NATURAL NTECH_HARMONIC_VALUE_12 BEAT DUR_4 REST END_BAR'.split()
        bar = decode_tokens(tokens)[0]
        self.assertEqual(bar['beats'][0]['notes'][0]['string'], 1)
        self.assertEqual(bar['beats'][0]['notes'][0]['harmonic'], {'type': 'natural', 'touch': 12.0})
        self.assertAlmostEqual(bar['beats'][0]['duration'], 1/3)
        self.assertTrue(bar['issues'])


if __name__ == '__main__': unittest.main()
