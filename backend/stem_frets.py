"""Re-read TAB digits touched by a diagonal slide or an AH label.

The known center of a hanging stem gives a second crop independent of
connected-component segmentation. Require notation ink as well as a digit.
"""
import re

import cv2
import numpy as np


def diagonal(ink, left, right, row, gap):
    """Signed direction of a stroke crossing the string between two digits."""
    band = ink[round(row-.42*gap):round(row+.42*gap), round(left):round(right)]
    if band.shape[1] < max(5, .38*gap):
        return 0
    counts = band.sum(axis=0)
    good = (counts > 0) & (counts <= gap*.4)
    if good.mean() < .8:
        return 0
    y = (np.arange(len(band)) @ band[:,good])/counts[good]
    k = max(1,len(y)//5)
    slope = y[-k:].mean()-y[:k].mean()
    if abs(slope) < .21*gap or np.mean(abs(y-np.linspace(y[0],y[-1],len(y)))) > gap*.09:
        return 0
    return 1 if slope < 0 else -1


def stem_frets(ink, rows, gap, left, right, tokens, unresolved, read_glyph):
    if gap < 11 or not tokens:
        return tokens
    region = ink[round(rows[-1]+gap*.55):round(rows[-1]+gap*3.4), left:right]
    if not region.size:
        return tokens
    stems = cv2.morphologyEx(region, cv2.MORPH_OPEN, np.ones((round(gap*1.35),1), np.uint8))
    stats = cv2.connectedComponentsWithStats(stems, 8)[2][1:]
    xs = sorted(float(left+x+(w-1)/2) for x,_,w,_,_ in stats if w < .35*gap)
    if not xs:
        return tokens

    def stem_fragment(n):
        # A stem crossing a string can leave a thin 1 or an L-shaped
        # fragment. A printed fret has a gap between the digit and shaft.
        s, x = n['string'], n['x']
        if n['raw'] not in ('0','1') or not any(t['string'] < s and abs(t['x']-x)<.35*gap for t in tokens):
            return False
        y = rows[s-1]
        a,b,c,d = n['bbox']
        if (n['raw']=='1' and c-a > .26*gap) or (n['raw']=='0' and b < y-.20*gap):
            return False
        lane = ink[round(y-.75*gap):round(y+.75*gap),a:c]
        return any(part.size and part.mean(axis=0).max() > .94 for part in
                   (lane[:round(gap)],lane[-round(.82*gap):]))

    tokens = [n for n in tokens if not stem_fragment(n)]

    def crop(s, x, radius=.26, height=.46):
        row = rows[s-1]
        box = [round(x-gap*radius),round(row-gap*height),round(x+gap*radius),round(row+gap*height)]
        a,b,c,d = box
        cut = ink[b:d,a:c]
        yy = np.where(cut)[0]
        if not len(yy) or yy.max()-yy.min()+1 < height*gap*1.48:
            return None
        digit, score, margin = read_glyph(cut)
        if not digit.isdigit() or score < .72 or margin < .02:
            return None
        return dict(string=s, x=x, bbox=box, raw=digit, fret=int(digit))

    def existing(s, x):
        return next((n for n in tokens if n['string']==s and abs(n['x']-x) < .46*gap), None)

    def put(new):
        old = existing(new['string'], new['x'])
        if old:
            if old.get('dead') or old.get('parenthesized') or old.get('harmonic') or old['fret'] >= 10:
                return
            tokens.remove(old)
        tokens.append(new)

    # A fingertip fret can touch the preceding '>' of a dense AH sequence.
    # Require the same touch interval to occur elsewhere in the measure.
    intervals = {n['harmonic']['touch'] for n in tokens if n.get('harmonic',{}).get('type')=='artificial'}
    for item in unresolved:
        # A connector between two digits can itself look like x, 5 or 1.
        # Both outer glyphs must have their own distinct hanging stems.
        if re.fullmatch(r'\d[\dx]\d',item.get('raw','')):
            s = item['string']
            left_edge, _, right_edge, _ = item['bbox']
            x = min(xs,key=lambda z:abs(z-(left_edge+gap*.25)))
            z = min(xs,key=lambda z:abs(z-(right_edge-gap*.25)))
            if (gap*1.4 < z-x < gap*2.6 and abs(x-left_edge-.25*gap) < .13*gap
                    and abs(right_edge-z-.25*gap) < .13*gap and not existing(s,x) and not existing(s,z)):
                a,b = crop(s,x),crop(s,z)
                if a and b and a['raw']==item['raw'][0] and b['raw']==item['raw'][-1]:
                    tokens.extend((a,b))
        match = re.fullmatch(r'[x0-9]<([0-9]{1,2})>', item.get('raw',''))
        if not match or not intervals:
            continue
        s = item['string']
        x = min(xs, key=lambda z:abs(z-item['bbox'][0]))
        if abs(x-item['bbox'][0]) > .5*gap:
            continue
        note = crop(s,x)
        if not note or int(match[1])-note['fret'] not in intervals:
            continue
        old = existing(s,x)
        if old and old.get('harmonic'):
            tokens.remove(old)
        elif old:
            continue
        note.update(harmonic={'type':'artificial','touch':int(match[1])-note['fret']},
                    raw=note['raw']+'<'+match[1]+'>', bbox=item['bbox'])
        tokens.append(note)

    for s in sorted({n['string'] for n in tokens}):
        row = rows[s-1]
        for x, z in zip(xs, xs[1:]):
            if (not gap*1.7 < z-x < gap*5 or (existing(s,x) and existing(s,z))
                    or not any(n['string']==s and min(abs(n['x']-x),abs(n['x']-z)) < 4*gap for n in tokens)):
                continue
            direction = diagonal(ink,x+.38*gap,z-.38*gap,row,gap)
            if not direction:
                continue
            a,b = crop(s,x),crop(s,z)
            if (not a or not b or (b['fret']-a['fret'])*direction <= 0
                    or any(n['string']==s and x+.46*gap < n['x'] < z-.46*gap for n in tokens)):
                continue
            a['slide'] = True
            put(a)
            put(b)

    # A long sloping connector can swallow the units digit of a double
    # fret. Check both digits against the stem, then check the direction.
    for note in tokens:
        if note['raw'] not in ('1','2'):
            continue
        s = note['string']
        x = next((v for v in xs if .18*gap < v-note['x'] < .43*gap),None)
        if x is None:
            continue
        z = next((v for v in xs if v > x+.5*gap),None)
        dest = existing(s,z) if z is not None else None
        if (not dest or not 2.1*gap < z-x < 6.8*gap or dest.get('dead')
                or dest.get('harmonic') or len(dest['raw']) != 2):
            continue
        units = crop(s,x+.30*gap)
        if not units:
            continue
        fret = 10*note['fret']+units['fret']
        if fret > 24 or (dest['fret']-fret)*diagonal(ink,x+.72*gap,z-.67*gap,rows[s-1],gap) <= 0:
            continue
        note.update(x=x,raw=str(fret),fret=fret,slide=True)
        note['bbox'][2] = units['bbox'][2]

    # A slide can run through the closing parenthesis of a held fret.
    # The digit, both stems and the connecting stroke must still agree.
    for item in unresolved:
        if not re.fullmatch(r'\(\d',item['raw']):
            continue
        s = item['string']
        x = min(xs,key=lambda v:abs(v-item['bbox'][2]+gap*.25))
        z = next((v for v in xs if v > x+.55*gap),None)
        dest = existing(s,z) if z is not None else None
        if not dest or existing(s,x) or not 1.7*gap < z-x < 3.4*gap or abs(x-item['bbox'][2]+.25*gap) > .16*gap:
            continue
        digit = crop(s,x)
        if not digit or digit['raw'] != item['raw'][1]:
            continue
        slope = diagonal(ink,x+.72*gap,z-.36*gap,rows[s-1],gap)
        if (dest['fret']-digit['fret'])*slope <= 0:
            continue
        digit.update(raw=item['raw']+')',parenthesized=True,slide=True)
        digit['bbox'][0],digit['bbox'][2] = item['bbox'][0],round(x+.56*gap)
        tokens.append(digit)

    # Small slide-in before a full-size target. Verify both the diagonal
    # through the string and a separate slur above it, not just the spacing.
    for note in tokens[:]:
        s, x = note['string'], note['x']
        if (not note['raw'].isdigit() or note['bbox'][3]-note['bbox'][1] > gap*.74
                or any(abs(z-x)<gap*.45 for z in xs)):
            continue
        row = rows[s-1]
        target = next((z for z in xs if gap*.92 < z-x < gap*2.2), None)
        if not target:
            continue
        full = existing(s,target)
        if (full and full['raw'].isdigit() and full['fret'] >= 10 and .95*gap < target-x < 1.65*gap
                and (full['fret']-note['fret'])*diagonal(ink,x+.25*gap,target-.63*gap,row,gap)>0):
            note['slide'] = True
            continue
        pair = target-x > gap*1.65
        if pair:
            if note['raw'] != '1':
                continue
            small = crop(s,x+.51*gap,.22,.39)
            a,b = crop(s,target-.3*gap,.21),crop(s,target+.3*gap,.26)
            if not (small and a and b) or a['raw'] != '1':
                continue
            main = dict(string=s, x=target, bbox=[a['bbox'][0],a['bbox'][1],b['bbox'][2],b['bbox'][3]],
                        raw='1'+b['raw'], fret=10+b['fret'])
            start, end = x+.78*gap,target-.52*gap
        else:
            main = crop(s,target,.23) or crop(s,target+.5,.21)
            start, end = x+.24*gap,target-.27*gap
        if not main:
            continue
        direction = diagonal(ink, start, end, row, gap)
        fret = 10+small['fret'] if pair else note['fret']
        if (main['fret']-fret)*direction <= 0:
            continue
        arc = ink[round(row-gap*1.45):round(row-gap*.62),round(x):round(target)]
        if not arc.size:
            continue
        # A full-width neighbouring string can cross this small slur.
        # Ignore straight rows only when both curved tips survive.
        if arc.mean(axis=1).max() > .94:
            arc = arc.copy()
            arc[arc.mean(axis=1) > .94] = 0
            if not (arc[:, :max(2,arc.shape[1]//4)].any() and arc[:, -max(2,arc.shape[1]//4):].any()):
                continue
        if arc.any(axis=0).mean() < .58:
            continue
        current = existing(s,target)
        if current and (current.get('parenthesized') or current.get('dead') or current.get('harmonic')
                        or current['fret'] not in (main['fret'], main['fret']%10)):
            continue
        if pair:
            note.update(x=x+.25*gap, raw=str(fret), fret=fret)
            note['bbox'][2] = small['bbox'][2]
        note.update(slide=True)
        put(main)
    from tab_recovery import crowded_frets
    crowded_frets(ink,rows,gap,xs,tokens,unresolved,read_glyph)
    return sorted(tokens, key=lambda n:n['x'])


def read_triplet_brackets(ink, bottom, gap, left, right, events, read_glyph):
    """Require a centered 3 between two facing bracket hooks under three stems."""
    band = ink[round(bottom+gap*2.76):round(bottom+gap*4.35),left:right]
    if not band.size or gap < 8:
        return
    _, labels, stats, _ = cv2.connectedComponentsWithStats(band, 8)
    attacks = sorted((e for e in events if not e.get('grace')), key=lambda e:e['x'])
    hooks = []
    for label,(x,y,w,h,_) in enumerate(stats[1:],1):
        if not (.45*gap < w < 5*gap and .22*gap < h < .65*gap):
            continue
        mask = labels[y:y+h,x:x+w] == label
        if mask[-max(1,round(.12*gap)):].mean(axis=1).max() < .84:
            continue
        width = max(1,round(gap*.11))
        for sign, edge in ((-1,0),(1,w-1)):
            side = mask[:,:width] if sign < 0 else mask[:,-width:]
            if side.mean(axis=0).max() >= .75:
                hooks.append((sign,x+edge,y+h))
    if len(hooks) < 2:
        return
    for label,(x,y,w,h,_) in enumerate(stats[1:],1):
        if not (.28*gap < w < .85*gap and .64*gap < h < 1.18*gap):
            continue
        digit, score, margin = read_glyph(labels[y:y+h,x:x+w]==label)
        if digit != '3' or score < .61 or margin < .015:
            continue
        for a,b,c in zip(attacks,attacks[1:],attacks[2:]):
            if (abs(b['x']-left-x-w/2) > gap*.32 or abs(2*b['x']-a['x']-c['x']) > gap*.4
                    or not a['duration'] or len({e['duration'] for e in (a,b,c)}) != 1
                    or any(e.get('tuplet') for e in (a,b,c))):
                continue
            if all(any(sign==side and abs(edge+left-event['x'])<gap*.25 and abs(base-y-h/2)<gap*.26
                       for sign,edge,base in hooks) for side,event in ((-1,a),(1,c))):
                for event in (a,b,c):
                    event.update(tuplet=[3,2],duration=event['duration']*2/3)
