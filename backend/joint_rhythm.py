"""Read connecting marks in the standard staff above TAB."""
from copy import deepcopy

import cv2
import numpy as np


def center(group):
    return sum(n['x'] for n in group) / len(group)


def has_arc(ink, start, end, y, gap):
    """Look for a curved stroke between two heads on the same line/space."""
    left, right = round(start + .86*gap), round(end - .86*gap)
    if right-left < 1.45*gap or end-start > 10*gap:
        return False
    # Use the outer edge: a printed staff line can intersect the crown.
    for sign in (-1, 1):
        ys = round(y) + sign*np.arange(round(.18*gap), round(1.36*gap)+1)
        if min(ys) < 0 or max(ys) >= len(ink):
            continue
        patch = ink[ys, left:right].copy()
        patch[patch.mean(axis=1) > .94] = 0
        xs = np.flatnonzero(patch.any(axis=0))
        if len(xs) < (right-left)*.6 or np.max(np.diff(xs), initial=0) > .4*gap:
            continue
        u = (xs-xs[0])/max(1, xs[-1]-xs[0])
        edge = len(ys)-1-patch[::-1, xs].argmax(axis=0)
        a, z = np.median(edge[u < .15]), np.median(edge[u > .85])
        crest = np.median(edge[(u > .35) & (u < .65)])
        if (crest-max(a, z) >= .14*gap and abs(a-z) < .3*gap
                and np.mean(abs(edge-(a+(z-a)*u+4*(crest-(a+z)/2)*u*(1-u)))) < .16*gap):
            return True
    return False


def tied_groups(ink, heads, groups, rests, gap, unresolved):
    """Use orphan heads only with an adjacent, pitch-matched printed arc.

    A new bass can accompany a tied melody. Never copy a muted stroke, a
    missing bass, or a string that already has a number in the target column.
    """
    columns = []
    for head in sorted(heads, key=lambda h: h['x']):
        if not columns or head['x']-columns[-1][0]['x'] > .45*gap:
            columns.append([])
        columns[-1].append(head)
    result = [list(group) for group in groups]
    for column in columns:
        x = center(column)
        prior = max((g for g in result if 2.9*gap < x-center(g) < 10*gap),
                    key=center, default=None)
        if not prior:
            continue
        start = center(prior)
        current = next((g for g in result if abs(x-center(g)) < .6*gap), [])
        if (any(start+.6*gap < center(g) < x-.6*gap for g in result)
                or any(start < r['x'] < x+.5*gap for r in rests)):
            continue
        old = [n for n in prior if not n.get('dead')]
        if len(column) <= sum(not n.get('dead') for n in current) or not old:
            continue
        source = sorted((h for h in heads if abs(h['x']-start) < gap*.55), key=lambda h:h['y'])
        if len(source) != len(old) or any(n.get('harmonic') for n in old):
            continue
        matches = []
        for note, head in zip(sorted(old, key=lambda n:n['string']), source):
            if any(n['string'] == note['string'] for n in current):
                continue
            if any(u.get('string') == note['string'] and u['bbox'][0]-gap*.35 < x < u['bbox'][2]+gap*.35
                   for u in unresolved):
                continue
            target = next((h for h in column if abs(h['y']-head['y']) < .28*gap
                           and h['direction'] == head['direction']), None)
            if target:
                matches.append((note, has_arc(ink, head['x'], target['x'], (head['y']+target['y'])/2, gap)))
        tied = [n for n, arc in matches if arc]
        if not tied:
            continue
        # Some arcs intersect a staff line. An otherwise empty TAB column
        # with an exact repeated chord and a visible tie confirms the stack.
        if not current and len(matches) == len(column):
            tied = [n for n, _ in matches]
        if len(tied) + sum(not n.get('dead') for n in current) != len(column):
            continue
        if not current:
            result.append(current)
        for old_note in tied:
            n = deepcopy(old_note)
            for key in ('parenthesized', 'slide'):
                n.pop(key, None)
            _, top, _, bottom = n['bbox']
            n.update(x=x, bbox=[x-.22*gap, top, x+.22*gap, bottom], tie=True,
                     inferredContinuation=True, linkEvidence={'state':'inferred',
                     'detail':'五线谱同音符头之间有延音线，六线谱对应弦没有新拨弦'})
            current.append(n)
    return sorted(result, key=center)


def single_beam(ink, x, y, xx, yy, gap, direction):
    """Check thickness along the slope, and exclude a second parallel beam."""
    if not 2.6*gap < xx-x < 8*gap or abs(yy-y) > min(2*gap, (xx-x)*.45):
        return False
    xs = np.arange(round(x+.25*gap), round(xx-.25*gap))
    line = y+(yy-y)*(xs-x)/(xx-x)
    def coverage(distance):
        ys = np.rint(line - direction*distance*gap).astype(int)
        if ys.min() < 0 or ys.max() >= len(ink):
            return 0
        return ink[ys, xs].mean()
    return (min(coverage(.08), coverage(.28)) > .76
            and max(min(coverage(d), coverage(d+.2)) for d in (.66, .8, .94)) < .65)


def muted_heads(ink, rows, gap, groups, heads, left, right):
    """An X notehead fails solid-head erosion. Read its stem and shared beam."""
    muted = [center(g) for g in groups if any(n.get('dead') for n in g)]
    if not muted:
        return []
    top = max(0, round(rows[0]-gap*6))
    cut = ink[top:round(rows[-1]+gap*6.5), left:right]
    mask = cv2.morphologyEx(cut, cv2.MORPH_OPEN, np.ones((round(2.65*gap) | 1, 1), np.uint8))
    stats = cv2.connectedComponentsWithStats(mask, 8)[2][1:]
    out = []
    for direction in (-1, 1):
        stems = sorted((left+x+w/2, top+y+(h-1 if direction > 0 else 0))
                       for x, y, w, h, _ in stats if w < .5*gap and
                       any(abs(center(g)-(left+x+w/2+direction*.52*gap)) < .45*gap for g in groups))
        for (a, y), (b, z) in zip(stems, stems[1:]):
            positions = (a+direction*.52*gap, b+direction*.52*gap)
            hits = [x for x in muted if min(abs(x-p) for p in positions) < gap*.42]
            if not hits:
                continue
            if not single_beam(ink, a, y, b, z, gap, direction):
                continue
            for x in hits:
                for head in heads:
                    if abs(head['x']-x) < .55*gap and head['direction']==direction and head['denominator']==4 and not head['dots']:
                        head.update(denominator=8, duration=.5)
                if not any(abs(h['x']-x) < .55*gap for h in heads+out):
                    out.append(dict(x=x, y=(y+z)/2, direction=direction, denominator=8, dots=0, dotted=False, duration=.5))
    return out
