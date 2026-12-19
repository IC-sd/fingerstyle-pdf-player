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
    def check_four_four(self, bars, count):
        self.assertEqual(len(bars), count)
        for m in bars:
            self.assertAlmostEqual(sum(b['duration'] for b in m['beats']), 4, msg=m['number'])
            self.assertTrue(all(b['duration'] or b.get('grace') for b in m['beats']), m['number'])

    def test_broken_heart_body_hits_are_separate_from_muted_brushes(self):
        _, bars = bars_until('Mr. Broken Heart', 93)
        for number in (11, 15, 47):
            notes = bars[number-1]['beats'][0]['notes']
            self.assertIn((5, 2), [(n['string'], n['fret']) for n in notes])
        self.check_four_four(bars, 93)
        for number in range(65, 69):
            beats = bars[number-1]['beats']
            self.assertEqual([b['duration'] for b in beats], [.5,.25,.25,.5,.25,.25,.25,.25,.5,1])
            self.assertEqual([b.get('percussion') for b in beats],
                             ['tap','slap',None,'slap','slap',None,None,'tap','tap','slap'])
            self.assertEqual([i for i,b in enumerate(beats) if b['notes']], [2,5])
            for i, direction in ((2,'down'),(5,'up')):
                self.assertEqual(beats[i]['stroke'], direction)
                self.assertEqual(sorted(n['string'] for n in beats[i]['notes'] if n.get('dead')), [4,5,6])

    def test_way_slides_repeated_and_sustained_harmonics(self):
        _, bars = bars_until('The Way I Still Love You', 76)
        self.check_four_four(bars, 76)
        for number, i in ((10,8),(33,9)):
            grace, main = bars[number-1]['beats'][i:i+2]
            self.assertTrue(grace.get('grace'))
            self.assertEqual([(n['string'],n['fret']) for n in grace['notes'] if n.get('slide')], [(3,2)])
            self.assertIn((3,4), [(n['string'],n['fret']) for n in main['notes']])
        repeated = bars[11]['beats'][8:11]
        for beat in repeated:
            note, = beat['notes']
            self.assertEqual((beat['duration'],note['string'],note['fret']), (.25,4,7))
            self.assertEqual(note['harmonic'], dict(type='natural',touch=7))
            self.assertFalse(note.get('tie'))
        beats = bars[20]['beats']
        self.assertTrue(any(n['string']==5 and n.get('dead') for n in beats[4]['notes']))
        self.assertEqual([(n['string'],n['fret']) for n in beats[5]['notes']], [(5,3)])
        beats = bars[32]['beats']
        self.assertEqual({n['string']:n['fret'] for n in beats[0]['notes']}, {1:2,5:3})
        self.assertEqual([(n['string'],n['fret']) for n in beats[-1]['notes'] if n.get('slideDown')], [(4,5)])
        held = bars[35]['beats'][6]
        note, = held['notes']
        self.assertTrue(note.get('tie'))
        self.assertEqual((note['string'],note['harmonic'],held['percussion']), (4,dict(type='natural',touch=7),'tap'))
        final, = bars[71]['beats'][-1]['notes']
        self.assertEqual((final['string'],final['fret'],final['harmonic']), (2,0,dict(type='artificial',touch=12)))

    def test_grace_turn_uses_both_slide_directions(self):
        _, bars = bars_until('leave me alone', 40)
        turn = bars[37]['beats'][5:8]
        self.assertEqual([b['duration'] for b in turn], [0,0,.5])
        self.assertEqual([(n['string'],n['fret'],bool(n.get('slide'))) for b in turn for n in b['notes']],
                         [(4,4,True),(4,5,True),(4,4,False)])

    def test_straight_stems_do_not_imply_percussion_or_ties(self):
        from tab_recovery import _crosses, _bow, body_hits
        rows = list(range(40,141,20))
        ink = np.zeros((200,320), dtype=np.uint8)
        ink[rows,:] = 1
        ink[40:170,30:300:40] = 1
        self.assertEqual(_crosses(ink,rows,20,0,320), [])
        self.assertFalse(_bow(ink,80,20,35,105,False))
        events = [dict(x=x,duration=.25,notes=[dict(string=s,dead=True) for s in (4,5,6)])
                  for x in (30,70,110,150)]
        original = deepcopy(events)
        body_hits(ink,rows,20,0,320,events,[4,4])
        self.assertEqual(events, original)

    def test_farewell_outlines_whole_notes_and_bass_only_mutes(self):
        _, bars = bars_until('诀别书',71)
        self.assertEqual(len(bars),71)
        for m in bars:
            self.assertAlmostEqual(sum(b['duration'] for b in m['beats']),4,msg=m['number'])
            self.assertTrue(all(b['duration'] or b.get('grace') for b in m['beats']))
        grace, main = bars[17]['beats']
        self.assertTrue(grace['grace'] and grace['hammerToNext'])
        self.assertEqual([(b['notes'][0]['fret'],b['duration']) for b in (grace,main)],[(9,0),(7,4)])
        self.assertEqual((bars[18]['tempo'], bars[63]['tempo']),(110,100))
        self.assertEqual({n['string'] for n in bars[18]['beats'][0]['notes'] if n.get('palmMute')},{5})
        self.assertFalse(any(n.get('palmMute') for n in bars[18]['beats'][3]['notes']))
        self.assertTrue(next(n for n in bars[19]['beats'][0]['notes'] if n['string']==5)['palmMute'])
        for number in (26,48,49):
            rest, = [b for b in bars[number-1]['beats'] if not b['notes']]
            self.assertEqual(rest['duration'],.5)
        for number,strings in ((48,{3,4,6}),(49,{4,5})):
            beats = bars[number-1]['beats']
            self.assertEqual([b['duration'] for b in beats[:3]],[.75,.25,.5])
            self.assertEqual({t['string'] for t in beats[4]['notes'] if t.get('tie')},strings)
        self.assertEqual([b.get('tuplet') for b in bars[39]['beats'][-3:]],[[3,2]]*3)
        chord, = bars[66]['beats']
        self.assertEqual((chord['duration'],chord['arpeggio'],chord['stroke']),(4,True,'down'))
        self.assertEqual({n['string']:n['fret'] for n in chord['notes']},{3:2,4:4,6:0})
        self.assertEqual(bars[-1]['beats'][0]['notes'][0]['harmonic'],dict(type='artificial',touch=12))

    def test_fractures_sliding_graces_tied_chords_and_rests(self):
        _, bars = bars_until('Fractures',88)
        self.assertEqual(len(bars),88)
        for m in bars:
            self.assertAlmostEqual(sum(b['duration'] for b in m['beats']),4,msg=m['number'])
            self.assertTrue(all(b['duration'] or b.get('grace') for b in m['beats']))
        for n in (21,23,61,63):
            beats = bars[n-1]['beats']
            self.assertEqual({t['string'] for t in beats[0]['notes'] if t.get('slideIn')},{1,3})
            ornaments = [b for b in beats if b.get('grace')]
            self.assertEqual(len(ornaments),4)
            self.assertEqual({t['string'] for t in ornaments[0]['notes'] if t.get('slide')},{1,3})
            self.assertEqual([(t['string'],t['fret'],bool(t.get('slide'))) for b in ornaments[1:] for t in b['notes']],
                             [(2,5,True),(2,6,True),(2,5,False)])
        for n in (20,60):
            harmonic = next(t for t in bars[n-1]['beats'][0]['notes'] if t['string']==1)
            self.assertEqual((harmonic['fret'],harmonic['harmonic']), (0,dict(type='artificial',touch=12)))
        for n in (20,22,60,62):
            beat = bars[n-1]['beats'][-2]
            self.assertEqual({t['string']:t['fret'] for t in beat['notes']},{1:5,3:5})
            self.assertTrue(all(t.get('slide') for t in beat['notes']),n)
        self.assertEqual({t['string'] for t in bars[21]['beats'][-3]['notes'] if t.get('slideDown')},{4,6})
        # The narrow strokes between strings 1 and 3 are stems. The real
        # first fret at the end of the pull-off has a distinct top serif.
        for number, indices in ((38,[3]),(39,[0,3]),(75,[10]),(77,[3,5])):
            for i in indices:
                self.assertIn((2,1), [(n['string'],n['fret']) for n in bars[number-1]['beats'][i]['notes']])
        for number in (66,68):
            beats = bars[number-1]['beats']
            self.assertEqual({n['string'] for n in beats[2]['notes']}, {1,3})
            self.assertIn((2,1), [(n['string'],n['fret']) for n in beats[4]['notes']])
        for i in (10,12,14):
            self.assertNotIn(2, [n['string'] for n in bars[67]['beats'][i]['notes']])
        for k in (2,6):
            held = bars[32]['beats'][k]
            self.assertEqual({t['string'] for t in held['notes'] if t.get('tie')},{2,3,4,5})
        self.assertEqual([(b['offset'],b['duration']) for b in bars[71]['beats'] if not b['notes']],[(2,.25),(3,.25)])

    def test_missing_stems_require_positive_engraving_evidence(self):
        from engraved_tab import _whole, _quarter_triplet
        beats = [dict(x=25, duration=0, notes=[dict(string=1,fret=7)])]
        self.assertFalse(_whole(beats,[],list(range(100,151,10)),10,0,230))
        self.assertEqual(beats[0]['duration'],0)
        beats = [dict(x=20*i, duration=1, denominator=4, notes=[dict(string=1,fret=7)]) for i in range(5)]
        label = dict(text='3',bbox=[58,132,62,138])
        self.assertFalse(_quarter_triplet(beats,[label],100,10))
        self.assertFalse(_quarter_triplet(beats,[dict(label,flags=2,bbox=[58,112,62,118])],100,10))
        self.assertFalse(any(b.get('tuplet') for b in beats))

    def test_silence_half_rests_parallel_slides_and_triplets(self):
        _, bars = bars_until('Silence', 76)
        self.assertEqual(len(bars),76)
        for bar in bars:
            self.assertAlmostEqual(sum(b['duration'] for b in bar['beats']),4,msg=bar['number'])
            self.assertTrue(all(b['duration'] or b.get('grace') for b in bar['beats']))
        self.assertEqual([i for i,b in enumerate(bars[0]['beats']) if b.get('hammerToNext')],[2,6,9])
        self.assertEqual({n['string']:n['fret'] for n in bars[20]['beats'][0]['notes']},{2:10,6:8})
        for number in (16,20,24,52,56,60):
            beats = bars[number-1]['beats']
            start, end = beats[-2:]
            self.assertEqual({n['string']:n['fret'] for n in start['notes'] if n.get('slide')},{2:12,4:12})
            self.assertEqual({n['string']:n['fret'] for n in end['notes']},{2:10,4:10})
        for number in (24,32,60,68):
            rest = bars[number-1]['beats'][2]
            self.assertEqual((rest['duration'],rest['notes']), (2,[]))
        for number in (32,68):
            self.assertEqual([b.get('tuplet') for b in bars[number-1]['beats'][-3:]],[[3,2]]*3)
        for number in (18,26,62):
            self.assertEqual({n['string'] for n in bars[number-1]['beats'][-2]['notes'] if n.get('slide')},{1,3})
        beats = bars[24]['beats']
        self.assertEqual([b['percussion'] for b in beats if b.get('percussion')],['tap','tap','slap','tap','slap'])
        self.assertTrue(all(n['tie'] for n in beats[6]['notes']))
        self.assertEqual([b.get('stroke') for b in beats if b.get('percussion')=='slap'],['down','down'])

    def test_quiet_tied_slide_drums_and_strokes(self):
        _, bars = bars_until('静悄悄',49)
        self.assertEqual(len(bars),49)
        self.assertEqual([sum(b['duration'] for b in m['beats']) for m in bars],[.75]+[4]*48)
        self.assertTrue(bars[0]['beats'][1]['hammerToNext'])
        for number in (6,8):
            beats = bars[number-1]['beats']
            held = next(n for n in beats[1]['notes'] if n['string']==3)
            self.assertEqual((held['fret'],held.get('tie'),held.get('slide')),(2,True,True))
            self.assertEqual(beats[2]['notes'][0]['fret'],5)
            self.assertEqual([n['string'] for n in beats[7]['notes']],[4])
            self.assertTrue(beats[8]['grace'] and beats[8]['notes'][0]['slide'])
        self.assertTrue(bars[8]['beats'][3]['notes'][0]['tie'])
        self.assertEqual([(b.get('stroke'),b.get('percussion'),len(b['notes'])) for b in bars[12]['beats'][9:11]],
                         [('down','tap',4)]*2)
        self.assertEqual([b.get('stroke') for b in bars[14]['beats'][-3:]],['up','down','up'])
        drums = bars[21]['beats'][:9]
        self.assertFalse(any(b['notes'] for b in drums))
        self.assertEqual([b.get('percussion') for b in drums], 'tap slap slap tap slap tap tap tap slap'.split())
        self.assertEqual({n['string'] for n in bars[36]['beats'][3]['notes'] if n.get('tie')},{3,4})

    def test_unmarked_rest_and_unaligned_or_isolated_marks_are_silent(self):
        from tab_marks import half_rest, read_right_hand
        ink = np.zeros((320,240),np.uint8)
        rows = list(range(100,201,20))
        events = [dict(x=x,duration=1,notes=[]) for x in (50,160)]
        ink[140:146,90:106] = 1  # hangs below the third line
        self.assertIsNone(half_rest(ink,rows,20,0,240,events))
        ink[134:140,90:106] = 1  # crosses the line
        self.assertIsNone(half_rest(ink,rows,20,0,240,events))
        ink[140:146,90:106] = 0
        self.assertEqual(half_rest(ink,rows,20,0,240,events)['duration'],2)
        for x in (50,120):
            ink[65:80,x-1:x+1] = 1
            for i in range(-6,7):
                for j in (-1,1):
                    y = 72 + round(i*j*.5)
                    ink[y:y+2,x+i] = 1
        read_right_hand(ink,rows,20,0,240,events)
        self.assertFalse(any(e.get('percussion') for e in events))
        events[1]['x'] = 120
        read_right_hand(ink,rows,20,0,240,events)
        self.assertEqual([e.get('percussion') for e in events],['slap','slap'])

    def test_tonight_slides_ornaments_and_final_flag(self):
        _, bars = bars_until('Call You Tonight', 105)
        self.assertEqual(len(bars), 105)
        self.assertEqual([m['number'] for m in bars if m.get('shortEnding')], [105])
        self.assertEqual([sum(b['duration'] for b in m['beats']) for m in bars], [2]+[4]*103+[.25])
        self.assertTrue(all(b['duration'] > 0 or b.get('grace') for m in bars for b in m['beats']))
        opening = bars[6]['beats']
        self.assertEqual([b['hammerToNext'] for b in opening[:4]], [True,True,False,True])
        self.assertEqual([next(n['fret'] for n in b['notes'] if n['string']==2) for b in opening[:5]], [3,1,3,0,1])
        for number in (13,17):
            n = next(t for t in bars[number-1]['beats'][0]['notes'] if t['string']==2)
            self.assertEqual((n['fret'],n.get('tie'),n.get('slide')), (5,True,True))
        slides = bars[23]['beats'][-4:]
        self.assertEqual([(b.get('grace',False),next(t['fret'] for t in b['notes'] if t['string']==2))
                          for b in slides], [(True,3),(False,5)]*2)
        self.assertTrue(all(b['notes'][0]['slide'] for b in slides[::2]))
        self.assertEqual(bars[81]['beats'][-1]['notes'][0]['harmonic'], {'type':'artificial','touch':12})
        self.assertTrue(all(t['harmonic']['touch']==12 for t in bars[86]['beats'][-1]['notes']))
        self.assertEqual([(n['string'],n['fret']) for n in bars[-1]['beats'][0]['notes']], [(3,2)])

    def test_insomnia_taps_fingering_half_note_and_final_chord(self):
        _, bars = bars_until('Insomnia', 105)
        self.assertEqual(len(bars), 105)
        for m in bars:
            self.assertAlmostEqual(sum(b['duration'] for b in m['beats']),4, msg=m['number'])
            self.assertTrue(all(b['duration'] > 0 or b.get('grace') for b in m['beats']))
        self.assertEqual([bool(b.get('tapping')) for b in bars[0]['beats']], [True,True,True,False]*2)
        def frets(beat):
            return {n['string']:n['fret'] for n in beat['notes']}
        self.assertEqual(frets(bars[2]['beats'][0]), {5:9,6:2})
        self.assertEqual(frets(bars[3]['beats'][4]), {5:7,6:5})
        self.assertEqual({t['string'] for t in bars[2]['beats'][-2]['notes'] if t.get('slide')}, {2,4})
        self.assertEqual([b['duration'] for b in bars[15]['beats']], [1]+[.5]*6)
        self.assertFalse(bars[15]['beats'][2]['notes'])
        self.assertTrue(bars[77]['beats'][-2]['grace'])
        hold = bars[83]['beats'][2]
        self.assertEqual((hold['duration'],frets(hold),hold['notes'][0]['tie']), (2,{2:0},True))
        for number in (7,24,56):
            self.assertTrue(next(n for n in bars[number-1]['beats'][0]['notes'] if n['string']==4)['tie'])
        chord = bars[-1]['beats'][0]
        self.assertEqual(frets(chord), {2:2,3:0,4:0,5:2,6:3})
        self.assertEqual((chord['duration'],chord['stroke'],chord['arpeggio']), (4,'down',True))

    def test_no_flag_or_whole_chord_from_bare_stems(self):
        from tab_marks import free_flags, circled_chord
        ink = np.zeros((220,180),np.uint8)
        ink[90:161,50:52] = 1
        self.assertEqual(free_flags(ink,110,50,20),0)
        ink[153:161,51:135] = 1
        self.assertEqual(free_flags(ink,110,50,20),0)
        group = [dict(string=s,raw='0',fret=0,x=50) for s in (2,3,4)]
        for y in (30,50,70):
            ink[y-8:y+8,45:55:2] = 1
            ink[y-8:y-6,45:55] = 1
        before = deepcopy(group)
        self.assertIsNone(circled_chord(ink,range(10,111,20),20,group,lambda _:('0',.95,.2)))
        self.assertEqual(group,before)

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
        for number in (5, 35, 73, 74, 75, 103, 105):
            for i in (2, 6):
                note = next(n for n in bars[number-1]['beats'][i]['notes'] if n['string'] == 2)
                self.assertEqual((note['fret'], note['harmonic']['touch']), (3, 12), number)
        for number in (49, 94):
            beat = bars[number-1]['beats'][0]
            self.assertTrue(beat['arpeggio'])
            self.assertEqual({n['string']: n['fret'] for n in beat['notes']}, {1:0, 2:0, 3:0, 4:2, 5:3})
        for number, i in ((94, 4), (95, 5)):
            self.assertEqual(bars[number-1]['beats'][i]['notes'][0]['fret'], 5)
        harmonics = [n for b in bars[33]['beats'] for n in b['notes'] if n.get('harmonic')]
        self.assertEqual([n['fret'] for n in harmonics], [2,0,3,0]*2)
        self.assertTrue(all(n['harmonic']['touch']==12 for n in harmonics))
        self.assertEqual([b['duration'] for b in bars[62]['beats']], [1]*4)
        self.assertEqual([b['duration'] for b in bars[84]['beats']], [3,.5,.25,.25])
        self.assertEqual(sorted((n['string'],n['fret']) for n in bars[84]['beats'][0]['notes']), [(1,2),(2,3),(3,2),(4,0)])

    def test_a_sole_tied_open_string_is_not_an_empty_bar(self):
        _, bars = bars_until('愿与愁', 60)
        for number in (14,16,46,48):
            beats = bars[number-1]['beats']
            self.assertEqual(sum(b['duration'] for b in beats),4)
            sustained = [b for b in beats if any(t.get('inferredContinuation') for t in b['notes'])]
            self.assertEqual([b['duration'] for b in sustained], [1,.75])
            self.assertTrue(all(b['notes'][0]['tie'] and b['notes'][0]['string']==2 for b in sustained))
        chord = bars[17]['beats'][0]
        self.assertEqual((chord.get('arpeggio'),chord['duration']), (True,.5))
        self.assertEqual({n['string']:n['fret'] for n in chord['notes']}, {2:0,3:0,4:0,5:2,6:3})
        self.assertEqual(sum(b['duration'] for b in bars[43]['beats']),4)
        beat, = bars[59]['beats']
        note, = beat['notes']
        self.assertEqual((note['string'], note['fret'], note.get('tie'), beat['duration']), (3,0,True,4))
        self.assertFalse(bars[59]['confirmed'])
