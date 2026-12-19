"""Small synthetic engraving cases that also run without the local PDF collection."""
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from joint_rhythm import tied_groups
from optical import split_fret_columns
from stem_frets import read_triplet_brackets


class PrintedConnections(unittest.TestCase):
    def test_new_bass_keeps_its_attack_and_only_the_tied_melody_continues(self):
        ink = np.zeros((120,150), np.uint8)
        cv2.ellipse(ink, (55,37), (16,6), 0, 180, 360, 1, 1)
        melody = dict(x=30, string=1, fret=5, bbox=[27,70,33,80])
        bass = dict(x=80, string=5, fret=3, bbox=[77,110,83,120])
        groups = [[melody],[bass]]
        heads = [dict(x=x, y=y, direction=1) for x,y in ((30,40),(80,40),(80,60))]
        result = tied_groups(ink,heads,groups,[],10,[])
        self.assertEqual(len(result[1]), 2)
        self.assertEqual(result[1][0],bass)
        self.assertTrue(result[1][1]['tie'])
        self.assertEqual(result[1][1]['fret'],5)
        self.assertNotIn('tie',melody)
        self.assertEqual(tied_groups(ink,heads,groups,[dict(x=55)],10,[]), groups)
        unread = [dict(string=1,bbox=[79,70,83,80])]
        self.assertEqual(tied_groups(ink,heads,groups,[],10,unread),groups)
        heads[1]['y'] += 5
        self.assertEqual(tied_groups(ink,heads,groups,[],10,[]), groups)

    def test_two_tens_need_two_distinct_stems(self):
        ink = np.zeros((200,160),np.uint8)
        rows = [20,35,50,65,80,95]
        glyphs = [dict(x=x,w=7,char=c) for x,c in zip((20,29,41,50),'1010')]
        ink[102:136,28:30] = 1
        self.assertEqual(split_fret_columns(glyphs,ink,rows,15), [glyphs])
        ink[102:136,49:51] = 1
        split = split_fret_columns(glyphs,ink,rows,15)
        self.assertEqual([''.join(g['char'] for g in part) for part in split], ['10','10'])

    def test_triplet_requires_both_hooks_and_a_readable_three(self):
        ink = np.zeros((170,160),np.uint8)
        ink[110:127,75:85] = 1
        ink[112:120,50:52] = 1
        ink[118:120,50:67] = 1
        events = [dict(x=x,duration=.25) for x in (51,80,109)]
        def detect(digit):
            read_triplet_brackets(ink,50,20,0,160,events,lambda _: (digit,.82,.12))
        detect('3')
        self.assertEqual([e['duration'] for e in events],[.25]*3)
        ink[112:120,108:110] = 1
        ink[118:120,93:110] = 1
        detect('8')
        self.assertEqual([e['duration'] for e in events],[.25]*3)
        detect('3')
        self.assertEqual([e['tuplet'] for e in events], [[3,2]]*3)
        self.assertAlmostEqual(sum(e['duration'] for e in events), .5)
