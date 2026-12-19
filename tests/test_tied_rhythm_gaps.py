"""Regressions read from the source PDF, plus rejection of ambiguous ties."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from links import resolve_document_links, _whole_bar_hold
from printed_rhythm import tied_half_stub
from recognizer import recognize


class PrintedTieRhythmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = next(Path(r'D:\yingyong\吉他').glob('*House*.pdf'), None)
        if source is None: raise unittest.SkipTest('Local source corpus unavailable')
        cls.score = recognize(str(source))

    def test_actual_hidden_stems_keep_pitch_harmonic_and_written_rhythm(self):
        for number, durations, strings, frets in [
            (87, [.5,.5,.5,.5,2], [5,2,1,1,1], [2,3,5,5,5]),
            (91, [.5,.5,1,2], [5,2,2,2], [2,3,3,3]),
            (92, [2,1,1], [2,2,2], [3,3,3]),
        ]:
            with self.subTest(measure=number):
                bar = self.score['measures'][number-1]
                self.assertEqual([b['duration'] for b in bar['beats']], durations)
                self.assertEqual([b['notes'][0]['string'] for b in bar['beats']], strings)
                self.assertEqual([b['notes'][0]['fret'] for b in bar['beats']], frets)
                self.assertFalse(bar['confirmed'])
        self.assertEqual([b['notes'][0].get('harmonic') for b in self.score['measures'][86]['beats'][2:]],
                         [{'type':'artificial','touch':12}]*3)
        self.assertEqual([bool(b['notes'][0].get('tie')) for b in self.score['measures'][91]['beats']], [True,True,False])

    def test_actual_whole_bar_ties_inherit_artificial_harmonic_without_repluck(self):
        bar = self.score['measures'][51]
        self.assertEqual([b['duration'] for b in bar['beats']], [4])
        self.assertEqual(bar['beats'][0]['denominator'], 1)
        notes = {n['string']: n for n in bar['beats'][0]['notes']}
        self.assertEqual({s:n['fret'] for s,n in notes.items()}, {2:5,5:2})
        self.assertEqual(notes[2]['harmonic'], {'type':'artificial','touch':12})
        self.assertNotIn('harmonic', notes[5])
        self.assertTrue(all(n['tie'] and n['parenthesized'] for n in notes.values()))
        self.assertEqual(bar.get('unresolved'), [])
        self.assertFalse(bar['confirmed'])

    def test_actual_whole_bar_chord_does_not_carry_a_dead_bass_note(self):
        bar = self.score['measures'][108]
        self.assertEqual([b['duration'] for b in bar['beats']], [4])
        self.assertEqual(sorted((n['string'],n['fret']) for n in bar['beats'][0]['notes']), [(1,0),(2,3)])
        self.assertTrue(all(n['tie'] for n in bar['beats'][0]['notes']))
        self.assertTrue(all(n['tie'] for n in self.score['measures'][109]['beats'][0]['notes']))


class TieGeometryRejectionTests(unittest.TestCase):
    def pair(self):
        def bar(index, x, top, duration):
            note = {'string':3,'fret':4,'bbox':[x-4,top+15,x+4,top+25],
                    'parenthesized':bool(index),'raw':'(4)' if index else '4'}
            if not index: note['harmonic']={'type':'artificial','touch':12}
            return {'id':f'm{index}','page':0,'staff':index,'source':'vector','confirmed':False,
                    'meter':[4,4],'status':'review','bbox':[40,top-20,360,top+90],
                    'staffGeometry':{'lines':[top+10*i for i in range(6)],'left':40,'right':360},
                    'issues':[],'unresolved':[],
                    'beats':[{'offset':0,'duration':duration,'denominator':4,'notes':[note]}]}
        first, second = bar(0,342,50,4), bar(1,74,140,0)
        out = {'items':[('c',fitz.Point(346,74),fitz.Point(350,68),fitz.Point(354,66),fitz.Point(359,66))]}
        inc = {'items':[('c',fitz.Point(42,156),fitz.Point(49,152),fitz.Point(63,152),fitz.Point(70,160))]}
        return first, second, [out,inc]

    def resolve(self, first, second, drawings):
        page = SimpleNamespace(rect=fitz.Rect(0,0,400,240),get_drawings=lambda:drawings,
                               get_pixmap=lambda **_:SimpleNamespace(width=400,height=240,samples=bytes([255])*96000))
        resolve_document_links({'capo':0,'measures':[first,second]}, [page])

    def test_harmonic_requires_parentheses_matching_pitch_and_both_half_arcs(self):
        for mode in ('unparenthesized','different-fret','different-harmonic','missing-arc','confirmed','dead-origin'):
            with self.subTest(mode=mode):
                first, second, drawings = self.pair()
                note = second['beats'][0]['notes'][0]
                if mode=='unparenthesized':note['parenthesized']=False
                if mode=='different-fret':note['fret']=5
                if mode=='different-harmonic':note['harmonic']={'type':'natural','touch':7}
                if mode=='missing-arc':drawings.pop()
                if mode=='confirmed':second['confirmed']=True
                if mode=='dead-origin':first['beats'][0]['notes'][0]['dead']=True
                before = deepcopy(second)
                self.resolve(first,second,drawings)
                self.assertEqual(second['beats'][0]['duration'],0)
                self.assertEqual(note.get('harmonic'),before['beats'][0]['notes'][0].get('harmonic'))
                self.assertFalse(note.get('tie'))

    def test_real_stem_and_unverified_chord_string_preclude_whole_bar_rule(self):
        first, second, drawings = self.pair()
        drawings.append({'items':[('l',fitz.Point(74,205),fitz.Point(74,215))]})
        self.resolve(first,second,drawings)
        self.assertEqual(second['beats'][0]['duration'],0)
        self.assertTrue(second['beats'][0]['notes'][0]['tie'])
        # Merely having some known ties must not fill an entire chord.
        first, second, drawings = self.pair()
        note = second['beats'][0]['notes'][0];note['tie']=True
        other = deepcopy(note);other['string']=5
        second['beats'][0]['notes'].append(other)
        self.assertFalse(_whole_bar_hold(second,second['beats'][0],{3},{'drawings':drawings}))

    def test_short_tick_is_not_a_half_note_without_a_real_incoming_tie(self):
        rows=[50+10*i for i in range(6)]
        a,z=fitz.Point(100,115),fitz.Point(100,125)
        curve=('c',fitz.Point(50,70),fitz.Point(63,64),fitz.Point(77,64),fitz.Point(90,70))
        self.assertTrue(tied_half_stub(a,z,rows,[curve]))
        self.assertFalse(tied_half_stub(a,z,rows,[]))
        flat=('c',fitz.Point(50,70),fitz.Point(63,70),fitz.Point(77,70),fitz.Point(90,70))
        self.assertFalse(tied_half_stub(a,z,rows,[flat]))
        self.assertFalse(tied_half_stub(fitz.Point(100,108),z,rows,[curve]))


if __name__ == '__main__':unittest.main()
