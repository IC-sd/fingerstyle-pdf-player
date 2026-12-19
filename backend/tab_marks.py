"""Small printed TAB symbols. All distances are relative to the string gap."""
import re

import cv2
import numpy as np


def half_rest(ink, rows, gap, left, right, events):
    """A half rest sits on the third line. A whole rest hangs below it."""
    y = rows[2]
    top = round(rows[1]+gap*.25)
    band = ink[top:round(y-.05*gap),left:right]
    if gap < 10 or not band.size or not events:
        return None
    blocks = []
    for a,b,w,h,area in cv2.connectedComponentsWithStats(band,8)[2][1:]:
        if (not .56*gap <= w <= 1.01*gap or not .21*gap <= h <= .47*gap
                or area < w*h*.86 or abs(top+b+h-y) > gap*.14):
            continue
        x = left+a+w/2
        if any(abs(e['x']-x)<.8*gap for e in events):
            continue
        lane = ink[round(y+.10*gap):round(y+.46*gap),left+a:left+a+w]
        if lane.any() or not min(e['x'] for e in events)<x<max(e['x'] for e in events):
            continue
        blocks.append(dict(x=x, y=y, rest=True, notes=[], denominator=2, duration=2, dotted=False))
    return blocks[0] if len(blocks)==1 else None


def free_flags(ink, bottom, stem, gap):
    """Count curved flags crossing a vertical cut beside an isolated stem."""
    left = max(0, round(stem - .36*gap))
    cut = ink[round(bottom+.55*gap):round(bottom+3*gap), left:round(stem+1.45*gap)]
    if gap < 10 or cut.shape[0] < 2*gap or cut.shape[1] < 1.5*gap:
        return 0
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cut, 8)
    label = labels[round(.5*gap), stem-left]
    x, y, w, h, _ = stats[label]
    if (not label or abs(left+x-stem) > .16*gap or y > .15*gap
            or not .68*gap <= w <= 1.04*gap or not 1.95*gap <= h <= 2.35*gap):
        return 0
    # A beam goes off the edge or has no thin upturned end.
    if not (labels[:round(.6*gap), x+round(.55*gap):x+w] == label).any(axis=1).all():
        return 0
    hits = np.flatnonzero(labels[:, stem-left+round(.32*gap)] == label)
    if not len(hits) or hits[0] < .8*gap:
        return 0
    runs = np.split(hits, np.flatnonzero(np.diff(hits) > 1)+1)
    return len(runs) if len(runs) <= 2 and all(len(run) >= .12*gap for run in runs) else 0


def centered_digit(ink, row, x, gap, read_glyph, radius=.28):
    box = [round(x-radius*gap), round(row-.43*gap), round(x+radius*gap), round(row+.445*gap)]
    a, b, c, d = box
    cut = ink[b:d, a:c]
    if (not cut.size or cut.any(axis=1).sum() < gap*.65 or cut.any(axis=0).sum() < gap*.36
            or cut.mean() > .70):
        return None
    char, score, margin = read_glyph(cut)
    if not char.isdigit() or score < .70 or margin < .025:
        return None
    return dict(raw=char, fret=int(char), bbox=box, x=x), score


def circled_chord(ink, rows, gap, group, read_glyph):
    """Whole-note ellipse can touch the digits at both ends of a chord."""
    x = float(np.median([n['x'] for n in group]))
    # A tight oval around open-string artificial harmonics can look like
    # an extra 1 or 7 before each printed touch point.
    harmonic = len(group)>=2 and all(re.fullmatch(r'0[17]<\d{1,2}>',n.get('raw',''))
                                    and n.get('harmonic',{}).get('type')=='artificial' for n in group)
    if not harmonic and (len(group) < 2 or any(abs(n['x']-x) > .16*gap or len(n['raw']) != 1
                             or n.get('dead') or n.get('harmonic') for n in group)):
        return None
    notes = {}
    for string, row in enumerate(rows, 1):
        digit = centered_digit(ink, row, x, gap, read_glyph)
        if digit:
            notes[string] = dict(digit[0], string=string)
    if harmonic:
        if set(notes)!={n['string'] for n in group} or any(n['fret'] for n in notes.values()):
            return None
        for original in group:
            touch = int(original['raw'].split('<')[1][:-1])
            if not 3 <= touch <= 24:
                return None
            notes[original['string']].update(raw=f'0<{touch}>', harmonic=dict(type='artificial',touch=touch))
    elif (len(notes)<3 or not all(n['string'] in notes for n in group) or max(notes)-min(notes)+1 > len(notes)+1
            or any(n['fret'] != notes[n['string']]['fret'] and n['string'] not in (min(notes),max(notes))
                   for n in group)):
        return None
    top, bottom = rows[min(notes)-1], rows[max(notes)-1]
    angles = np.arange(80)*np.pi/40
    xs = np.rint(x+(.57 if harmonic else .80)*gap*np.cos(angles)).astype(int)
    ys = np.rint((top+bottom)/2+(bottom-top+gap)*.5*np.sin(angles)).astype(int)
    if xs.min() < 2 or ys.min() < 2 or xs.max()+2 >= ink.shape[1] or ys.max()+2 >= ink.shape[0]:
        return None
    hits = np.logical_or.reduce([ink[ys+j,xs+i] for i in (-1,0,1) for j in (-1,0,1)])
    if hits.reshape(4,-1).mean(axis=1).min() < (.95 if harmonic or len(group)==2 or max(notes)-min(notes)+1!=len(notes) else .85):
        return None
    group[:] = notes.values()
    result = dict(denominator=1, duration=4, dotted=False)
    # The wavy shaft and a broad arrowhead above it mean bass to treble.
    shaft = ink[round(top-.5*gap):round(bottom+.5*gap),round(x-1.36*gap):round(x-.86*gap)]
    if (shaft.size and shaft.any(axis=1).mean() > .93
            and shaft[:round(.5*gap)].mean() > .49 and shaft[round(.6*gap):].mean() < .48):
        result.update(stroke='down', arpeggio=True)
    return result


def letter(mask):
    """Classify the strokes of a printed serif H or P, or a circled T."""
    h, w = mask.shape
    m = cv2.resize(mask.astype(np.uint8), (21,21), interpolation=cv2.INTER_NEAREST).astype(bool)
    if .88 < w/h < 1.14:
        if (m[:4,7:14].any(axis=0).all() and m[-4:,7:14].any(axis=0).all()
                and m[6:15,:4].any(axis=1).all() and m[6:15,-4:].any(axis=1).all()
                and m[4:8,6:15].any(axis=0).all() and m[7:16,9:13].any(axis=1).all()
                and not m[9:15,5:8].any() and not m[9:15,14:16].any()):
            return 'T'
    if not m[2:19,:9].any(axis=1).all():
        return None
    if (.78 < w/h < 1.18 and m[2:19,13:].any(axis=1).all() and m[7:13,6:15].any(axis=0).all()
            and not m[3:7,9:12].any() and not m[14:18,9:12].any()):
        return 'H'
    if (.50 < w/h < .86 and m[:9,14:].any(axis=1).sum() >= 7 and not m[13:19,12:].any()
            and m[8:13,6:15].any(axis=0).all() and not m[4:7,10:13].any()):
        return 'P'
    return None


def arpeggio_columns(ink, rows, gap, groups):
    """A sweep shaft can be segmented as several 1s just before a chord."""
    for group, chord in zip(groups[:],groups[1:]):
        if (len(chord)<3 or not all(n['raw']=='1' for n in group)
                or len({n['string'] for n in chord}) < 3):
            continue
        x = float(np.median([n['x'] for n in group]))
        if not .72*gap < chord[0]['x']-x < 1.22*gap:
            continue
        first = rows[min(n['string'] for n in chord)-1]
        last = rows[max(n['string'] for n in chord)-1]
        # A continuous, wavy line passes through the gaps as well as the
        # lower beam lane. A numeral's stem starts below its fret.
        a, b = round(x-gap*.35),round(x+gap*.35)
        shaft = ink[round(first+.53*gap):round(last+1.25*gap),a:b]
        head = ink[round(first+.1*gap):round(first+.86*gap),a:b]
        if (not shaft.size or not head.size or shaft.any(axis=1).mean() < .97
                or head.sum(axis=1).max() < .36*gap or shaft.mean() > .55):
            continue
        widths = shaft.sum(axis=1)
        body = widths[widths < .55*gap]
        if not len(body) or np.median(widths) < .15*gap or np.ptp(body) < .08*gap:
            continue
        groups.remove(group)
        chord[0]['arpeggioMark'] = True


def right_hand_mark(mask, gap):
    """Read a down-bow, V or six-rayed star, independent of staff scale."""
    h,w = np.array(mask.shape)/gap
    m = cv2.resize(mask.astype(np.uint8), (15,15), interpolation=cv2.INTER_NEAREST)
    if (.72 < w < 1.02 and .73 < h < 1.06 and m[1:6,1:14].mean() > .87
            and m[7:14,:4].any(axis=1).all() and m[7:14,-4:].any(axis=1).all()
            and not m[8:,5:10].any()):
        return 'down'
    if (.48 < w < .84 and 1.08 < h < 1.54 and m[:7,:6].any(axis=1).all()
            and m[:7,9:].any(axis=1).all() and not m[:5,6:9].any()
            and not m[10:,:4].any() and not m[10:,-3:].any()
            and m[8:,5:11].any(axis=1).all()):
        return 'up'
    if (.56 < w < .88 and .60 < h < .91 and m[:,5:10].any(axis=1).all()
            and m[6:10,5:11].mean() > .55):
        for side in (m[:,:4],m[:,-3:]):
            if (side[:2].any() or side[-2:].any() or side[7:9,:].mean() > .18
                    or not side[2:7].any() or not side[9:13].any()):
                return None
        return 'star'
    return None


def read_right_hand(ink, rows, gap, left, right, events):
    timed = [e for e in events if e['duration'] and not e.get('grace')]
    if not timed:
        return
    stars = []
    for row,lo,hi,kind in ((rows[0],-4.2,-.35,'slap'),(rows[-1],2.8,4.32,'tap')):
        top = max(0,round(row+lo*gap))
        band = ink[top:round(row+hi*gap),left:right]
        if not band.size:
            continue
        _,labels,stats,_ = cv2.connectedComponentsWithStats(band,8)
        for label,(x,y,w,h,_) in enumerate(stats[1:],1):
            if not (.47*gap < w < 1.03*gap and .59*gap < h < 1.55*gap):
                continue
            cx = left+x+w/2
            event = min(timed,key=lambda e:abs(e['x']-cx))
            if abs(event['x']-cx) > .22*gap:
                continue
            symbol = right_hand_mark(labels[y:y+h,x:x+w] == label,gap)
            dy = abs(top+y+h/2-row)/gap
            if symbol == 'star' and (.82 < dy < 2.35 if kind=='slap' else 3.14 < dy < 3.9):
                stars.append((event,kind))
            elif (kind=='slap' and symbol in ('down','up') and .9 < dy < 3.6
                    and not event.get('arpeggio') and sum(not n.get('tie') for n in event['notes']) >= 2):
                event['stroke'] = symbol
    # Avoid treating isolated annotations or asterisks in text as percussion.
    for event,kind in stars:
        if len(stars) >= 2 or event.get('stroke'):
            event['percussion'] = kind


def _parallel_slash(ink, row, gap, start, end, change, *, grace=False):
    # A thin horizontal string can hide the slope when scanning columns.
    # Read the two halves by row, excluding the string itself. Accept this
    # fallback only for matching slashes on more than one string.
    if not (1.25 if grace else 1.65)*gap < end-start < 2.75*gap:
        return False
    cut = ink[round(row-.44*gap):round(row+.44*gap),round(start+.43*gap):round(end-.43*gap)]
    counts = cut.sum(axis=1)
    keep = (counts>0) & (counts<.57*gap)
    y = np.flatnonzero(keep)
    if len(y)<max(5,.34*gap) or not .35*gap < y[-1]-y[0] < .68*gap:
        return False
    x = (cut[keep] @ np.arange(cut.shape[1])) / counts[keep]
    return (abs(y.mean()-len(cut)/2)<.10*gap and abs(x.mean()-cut.shape[1]/2)<.12*gap
            and abs(x[-1]-x[0])>(.23 if grace else .38)*gap and (x[0]-x[-1])*change>0
            and abs(np.corrcoef(y,x)[0,1])>.97)


def _slide_in(ink, row, x, gap):
    """Unnumbered rising slash ending just to the left of a fret."""
    cut = ink[round(row-.37*gap):round(row+.38*gap),max(0,round(x-1.50*gap)):round(x-.42*gap)]
    if cut.shape[1] < gap:
        return False
    counts = cut.sum(axis=1)
    keep = (counts>0) & (counts<.35*gap)
    if keep.mean()<.72:
        return False
    y = np.flatnonzero(keep)
    centers = cut[keep] @ np.arange(cut.shape[1]) / counts[keep]
    return (centers[0]-centers[-1] > .46*gap and
            np.mean(np.abs(centers + y - gap*.87)) < .12*gap)


def _ornaments(ink, rows, gap, events, marks, letters):
    from continuations import compact_arc
    for a,b,c in zip(events,events[1:],events[2:]):
        if a['duration'] or b['duration'] or any(len(e['notes'])!=1 for e in (a,b,c)):
            continue
        first,mid,last = (e['notes'][0] for e in (a,b,c))
        s = first['string']
        if (not all(t['string']==s and t.get('raw','').isdigit() for t in (mid,last))
                or not first.get('raw','').isdigit() or first['fret']!=last['fret'] or first['fret']==mid['fret']
                or max(t['bbox'][3]-t['bbox'][1] for t in (first,mid)) > gap*.78
                or not .8*gap < b['x']-a['x'] < 1.55*gap or not .8*gap < c['x']-b['x'] < 1.55*gap
                or not compact_arc(ink,first,c['x'],rows[s-1],gap,False)):
            continue
        if c['duration']:
            # H and P must each be printed above the matching interval.
            if not (first['fret']<mid['fret'] and any(a['x']<x<b['x'] and code=='H' for x,code,_ in marks)
                    and any(b['x']<x<c['x'] and code=='P' for x,code,_ in marks)):
                continue
            a['hammerToNext'] = b['hammerToNext'] = True
            small = (a,b)
        else:
            # The small italic "sl." comprises a short s, taller l and
            # period, above the middle of the arch. Require a main attack.
            target = next((e for e in events if e['x']>c['x']),None)
            if (not target or not target['duration'] or not .75*gap < target['x']-c['x'] < 1.6*gap
                    or not any(t['string']==s and not t.get('dead') for t in target['notes'])
                    or last['bbox'][3]-last['bbox'][1] > .78*gap):
                continue
            glyphs = [((x-b['x'])/gap, y,w/gap,h/gap) for x,y,w,h in letters if abs(x-b['x']) < .55*gap]
            if not (any(-.28<x<0 and .7<y<1.18 and .32<h<.52 for x,y,w,h in glyphs)
                    and any(.06<x<.34 and .78<y<1.25 and .53<h<.79 for x,y,w,h in glyphs)
                    and any(.26<x<.55 and .54<y<.97 and h<.18 and w<.18 for x,y,w,h in glyphs)):
                continue
            # At small sizes an open 6 can resemble 8. Inspect the
            # upper-right gap in the original ink, above its closed bowl.
            if mid['fret']==8:
                row, x = rows[s-1], mid['x']
                digit = ink[round(row-.36*gap):round(row+.36*gap),round(x-.28*gap):round(x+.28*gap)]
                edge = digit[:,round(digit.shape[1]*.62):].any(axis=1)
                if (len(edge)>=10 and not edge[round(len(edge)*.30):round(len(edge)*.39)].all()
                        and edge[:round(len(edge)*.28)].any() and edge[round(len(edge)*.46):].mean()>.68):
                    mid.update(raw='6',fret=6)
            first['slide'] = mid['slide'] = True
            small = (a,b,c)
        for beat in small:
            beat.update(grace=True,denominator=16,dotted=False)


def read_techniques(ink, rows, gap, left, right, events, read_glyph):
    """Require a printed symbol and compatible neighbouring notes."""
    from stem_frets import diagonal
    events = sorted(events, key=lambda e:e['x'])
    top = max(0, round(rows[0]-gap*3.2))
    cut = ink[top:round(rows[0]-gap*.30), left:right]
    if not events or not cut.size or gap < 10:
        return
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cut, 8)
    read_right_hand(ink, rows, gap, left, right, events)
    marks = []
    dashes = [(left+a,top+b) for a,b,w,h,_ in stats[1:]
              if .24*gap <= w <= .53*gap and .06*gap <= h <= .2*gap]
    for label, (a,b,w,h,_) in enumerate(stats[1:],1):
        if not (.39*gap < w < 1.22*gap and .54*gap < h < 1.22*gap):
            continue
        x = left+a+w/2
        y = (rows[0]-top-b-h/2)/gap
        code = letter(labels[b:b+h,a:a+w] == label)
        if code == 'T' and h > .94*gap and 1 < y < 2.8:
            event = min(events, key=lambda e:abs(e['x']-x))
            if not event['notes'] or abs(event['x']-x) > .2*gap or not event['duration']:
                continue
            event['tapping'] = True
            # A printed tapping arrow sometimes touches one digit of a
            # chord. Require independent crops of that aligned digit.
            for s, row in enumerate(rows, 1):
                if any(n['string']==s for n in event['notes']):
                    continue
                readings = [d for dx in (0, .04) for radius in (.24,.26,.28,.30)
                            if (d:=centered_digit(ink,row,event['x']+dx*gap,gap,read_glyph,radius))]
                if len(readings) >= 2 and len({d[0]['fret'] for d in readings}) == 1:
                    digit, score = max(readings,key=lambda item:item[1])
                    if digit['fret'] != 1 and score >= .78:
                        event['notes'].append(dict(digit, string=s))
        elif code in ('H','P') and (.78 < y < 1.3 or 1.77 < y < 2.25) and h < .82*gap:
            marks.append((x,code,y))
    if events[0]['duration'] and len(events[0]['notes']) >= 2:
        slides = [n for n in events[0]['notes'] if n['fret'] and not n.get('tie') and
                  _slide_in(ink,rows[n['string']-1],n['x'],gap)]
        if len(slides)>=2 or (len(slides)==1 and slides[0]['string']==1):
            for n in slides:
                n['slideIn'] = True
    # Mirroring a pair of falling, open-ended slides gives the same glyph
    # as an entry from below. Exclude slides with written destinations.
    for event,target in zip(events,events[1:]):
        if (not event['duration'] or len(event['notes']) < 2
                or target['x']-event['x'] < 2.35*gap):
            continue
        falling = [n for n in event['notes'] if n['fret'] and not n.get('slide')
                   and not any(t['string']==n['string'] for t in target['notes'])
                   and _slide_in(ink[:,::-1],rows[n['string']-1],ink.shape[1]-n['x'],gap)]
        if len(falling)>=2:
            for note in falling:
                note['slideDown'] = True
    if any(not b['duration'] for b in events):
        letters = [(left+a+w/2,(rows[0]-top-b-h/2)/gap,w,h) for a,b,w,h,_ in stats[1:] if w<gap*.4]
        _ornaments(ink,rows,gap,events,marks,letters)
        from tab_recovery import marked_graces
        marked_graces(ink, rows, gap, events, marks, letters)
    for e,f in zip(events, events[1:]):
        if not .76*gap < f['x']-e['x'] < 6.3*gap:
            continue
        parallel = []
        for n in e['notes']:
            dest = next((d for d in f['notes'] if d['string']==n['string']), None)
            # A dashed AH extension over a repeated bracketed chord
            # carries the touch point but is not itself a tie.
            if (dest and dest.get('parenthesized') and dest['fret']==n['fret']
                    and n.get('harmonic',{}).get('type')=='artificial'):
                line = sorted((x,y) for x,y in dashes if e['x'] < x < f['x'] and .8*gap < rows[0]-y < 1.5*gap)
                if (len(line) >= 3 and f['x']-line[-1][0] < .65*gap
                        and all(.48*gap < z-x < .9*gap and abs(y-v) < gap*.1
                                for (x,y),(z,v) in zip(line,line[1:]))):
                    dest['harmonic'] = dict(n['harmonic'])
            if not dest or n.get('dead') or dest.get('dead') or dest.get('tie') or n['fret']==dest['fret']:
                continue
            change = dest['fret'] - n['fret']
            if (not n.get('slide') and len(n['raw']) == len(dest['raw']) == 1
                    and diagonal(ink,n['x']+.54*gap,dest['x']-.54*gap,rows[n['string']-1],gap)*change > 0):
                n['slide'] = True
            if (len(e['notes'])>=2 and len(f['notes'])>=2 and n['raw'].isdigit() and dest['raw'].isdigit()
                    and len(n['raw'])==len(dest['raw'])==1
                    and _parallel_slash(ink,rows[n['string']-1],gap,n['x'],dest['x'],change)):
                parallel.append((n,change))
            if not n.get('slide') and any(e['x'] < x < f['x'] and abs(x-(e['x']+f['x'])/2) < .38*gap
                                          and code == ('H' if change > 0 else 'P') and (y < 1.3 or n['string']==1)
                                          for x,code,y in marks):
                e['hammerToNext'] = True
        for note,change in parallel:
            if any(other['string']!=note['string'] and shift*change>0 for other,shift in parallel):
                note['slide'] = True
        # A vertical connector between two sliding frets can resemble
        # a 1. It has neither a digit head nor a foot outside its shaft.
        paired = {n['string'] for n in e['notes'] if n.get('slide')}
        for n in e['notes'][:]:
            s = n['string']
            if n.get('raw')!='1' or not {s-1,s+1} <= paired:
                continue
            a,b,c,d = n['bbox']
            if c-a > .24*gap or d-b < .7*gap:
                continue
            cut = ink[b:d,a:c]
            widths = cut.sum(axis=1)
            if (widths[:len(cut)//3].max() <= .13*gap and widths[-len(cut)//3:].max() <= .13*gap
                    and cut.mean(axis=0).max()>.9):
                e['notes'].remove(n)


def short_ending(page, measures, cache):
    """Only accept a printed short final bar with a flag and a thin/thick end rule."""
    if len(measures) < 2 or page.number != len(page.parent)-1:
        return
    previous, bar = measures[-2:]
    if (bar.get('rhythmSource') != 'tab' or bar.get('voices') or len(bar['beats']) != 1
            or any(u.get('string') for u in bar.get('unresolved', []))
            or abs(sum(b['duration'] for b in previous['beats'])-previous['meter'][0]*4/previous['meter'][1]) > .001):
        return
    beat = bar['beats'][0]
    if (len(beat['notes']) != 1 or beat.get('grace') or beat.get('dotted')
            or beat['denominator'] != 16 or beat['duration'] != .25):
        return
    from printed_rhythm import page_ink
    scale = min(3, 3000/page.rect.width, (16_000_000/(page.rect.width*page.rect.height))**.5)
    rows = [y*scale for y in bar['staffGeometry']['lines']]
    gap = (rows[-1]-rows[0])/5
    left, _, right, _ = [round(v*scale) for v in bar['bbox']]
    if not 2*gap < right-left < 7*gap:
        return
    ink = page_ink(page,scale,cache)
    rules = ink[round(rows[0]):round(rows[-1]),round(right-gap*.85):round(right+gap*.55)]
    columns = np.flatnonzero(rules.mean(axis=0) > .92)
    lines = np.split(columns,np.flatnonzero(np.diff(columns)>1)+1)
    if (len(lines) != 2 or not 0 < len(lines[0]) < gap*.18 or len(lines[1]) < gap*.24
            or lines[1][0]-lines[0][-1] < gap*.16):
        return
    x = round(beat['x']*scale)
    if free_flags(ink,rows[-1],x,gap) != 2:
        return
    bar['shortEnding'] = True
    bar['issues'] = [s for s in bar['issues'] if '时值合计' not in s]
    beat['rhythmEvidence'] = dict(state='inferred',detail='终止双线前独立的双符尾音符，短尾小节按十六分音符播放')
