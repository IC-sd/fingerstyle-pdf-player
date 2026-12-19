"""Read unnumbered TAB stems only when a short curved tie identifies the string."""
from copy import deepcopy
import cv2
import numpy as np


def outer_arc(ink, previous, x, row, gap, below=False):
    """An outside-string tie can rise above the one-space interline crop.

    Require both tips at the two columns, a continuous thin arch, and a
    higher centre. This excludes a straight beam or half a slur to a later
    fret. The caller also requires a separate unoccupied rhythm stem.
    """
    origin = (previous['bbox'][0] + previous['bbox'][2]) / 2
    if not gap * .68 < x - origin < gap * 5:
        return None
    left, right = max(0, round(origin)), min(ink.shape[1], round(x) + 1)
    direction = 1 if below else -1
    ys = np.rint(row + direction * np.arange(round(.40*gap), round(1.55*gap))).astype(int)
    if len(ys) < 4 or ys.min() < 0 or ys.max() >= ink.shape[0] or right-left < 6:
        return None
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink[ys, left:right], 8)
    for idx in range(1, count):
        a, b, w, h, _ = stats[idx]
        if a > .38*gap or right-left-a-w > .38*gap or not .24*gap <= h <= .9*gap:
            continue
        mask = labels[b:b+h, a:a+w] == idx
        if w < max(6, .5*gap) or mask.sum(axis=0).max() > max(4, .32*gap):
            continue
        profile = (mask.argmax(axis=0) + h-1-mask[::-1].argmax(axis=0)) / 2
        edge = max(1, w//8)
        tips = [np.median(profile[:edge]), np.median(profile[-edge:])]
        crown = np.median(profile[w*2//5:w*3//5+1])
        if (crown-max(tips) >= max(1.5, .18*gap) and abs(tips[0]-tips[1]) <= .18*gap
                and np.abs(np.diff(profile)).max() <= max(2, .18*gap)):
            return [left+a, min(ys[b], ys[b+h-1]), left+a+w, max(ys[b], ys[b+h-1])+1]
    return None


def compact_arc(ink, previous, x, row, gap, below):
    """A short GP tie may cross the neighbouring string or end before the stem."""
    origin = (previous['bbox'][0] + previous['bbox'][2]) / 2
    distance = x - origin
    if not gap*1.05 < distance < gap*3.5:
        return None
    left, right = round(origin), round(x)+1
    start, end = (.08, .65) if below else (.52, 1.4)
    ys = np.rint(row + (1 if below else -1)*np.arange(round(gap*start),round(gap*end))).astype(int)
    if len(ys)<5 or ys.min()<0 or ys.max()>=ink.shape[0] or left<0 or right>ink.shape[1]:
        return None
    band = ink[ys,left:right].copy()
    if below:
        # A bass-string tie can join the two downstems at its tips. Remove
        # only the vertical ink there, leaving both sides of the arch.
        vertical = band.mean(axis=0) > .57
        edge = np.minimum(np.arange(right-left), np.arange(right-left)[::-1])
        band[:,vertical & (edge < .22*gap)] = 0
    # Exclude the long straight string, retaining the two tips and crown.
    band[band.mean(axis=1) > .88] = 0
    active = np.flatnonzero(band.any(axis=0))
    if not len(active):
        return None
    for part in np.split(active,np.where(np.diff(active)>max(2, gap*.14))[0]+1):
        a, z = part[0], part[-1]
        if (not gap*.63 <= z-a <= gap*2.55 or abs((a+z)/2 - distance/2)>gap*.27
                or a>gap*.82 or distance-z>gap*1.12 or len(part)<(z-a)*.78):
            continue
        mask = band[:,part]
        if mask.sum(axis=0).max()>max(4,gap*.28):
            continue
        profile = (mask.argmax(axis=0)+len(ys)-1-mask[::-1].argmax(axis=0))*.5
        u = (part-a)/(z-a)
        base = np.median(profile[(u<.14)|(u>.86)])
        rise = np.median(profile[(u>.36)&(u<.64)])-base
        if rise < gap*.145 or abs(profile[0]-profile[-1])>gap*.16:
            continue
        if np.mean(np.abs(profile-(base+rise*(1-(2*u-1)**2))))>gap*.095:
            continue
        return [int(left+a),int(ys.min()),int(left+z+1),int(ys.max())+1]
    return None


def short_tie(ink, previous, x, rows, gap, max_width=2.5):
    row = rows[previous['string'] - 1]
    if previous['string'] in (1, 6):
        outer = outer_arc(ink, previous, x, row, gap, below=previous['string'] == 6)
        if outer:
            return outer
    compact = compact_arc(ink, previous, x, row, gap, previous['string'] == 6)
    if compact:
        return compact
    if previous['string'] >= 4:
        # GP places the usual lower arc farther from the string than the
        # short, offset version just checked.
        lower = compact_arc(ink, previous, x, row+.49*gap, gap, True)
        if lower:
            return lower
    left = max(0, round(previous['bbox'][2] + gap * .08))
    right = min(ink.shape[1], round(x - gap * .25))
    top, bottom = max(0, round(row - gap)), min(ink.shape[0], round(row - gap * .08))
    if right - left < gap * .4 or bottom <= top: return None
    cut = ink[top:bottom, left:right]
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cut, 8)
    for label in range(1, count):
        a, b, w, h, area = stats[label]
        if not (gap * .45 <= w <= gap * max_width and gap * .16 <= h <= gap * .85 and area >= gap * .35): continue
        if max_width > 2.5 and (left+a > left+gap*.9 or left+a+w < right-gap*.9): continue
        component = labels[b:b+h, a:a+w] == label
        heights = np.array([np.median(np.where(component[:, col])[0]) if component[:, col].any() else np.nan for col in range(w)])
        if np.isnan(heights).mean() > .15: continue
        quarter = max(1, w // 4)
        start, end, center = np.nanmedian(heights[:quarter]), np.nanmedian(heights[-quarter:]), np.nanmedian(heights[w//3:max(w//3+1,2*w//3)])
        if min(start - center, end - center) >= max(1, gap * .12):
            return [left+a, top+b, left+a+w, top+b+h]
    # A tie over an inner string can touch the string above it at the crown.
    # Both descending arms must be visible between the strings, with their
    # tips at the fret and the empty stem. A straight staff line has no arms.
    if previous['string'] > 1:
        above = rows[previous['string'] - 2]
        left = max(0, round((previous['bbox'][0] + previous['bbox'][2]) / 2))
        right = min(ink.shape[1], round(x) + 1)
        top, bottom = round(above + gap * .10), round(row - gap * .38)
        if top < 0 or bottom <= top or not gap*.8 <= right-left <= gap*max_width:
            return None
        band = ink[top:bottom, left:right]
        w = band.shape[1]
        peaks = np.where(band.any(axis=0), band.shape[0]-1-band[::-1].argmax(axis=0), -1)
        arms = [peaks[:w//2], peaks[w//2:][::-1]]
        for arm in arms:
            seen = np.flatnonzero(arm >= 0)
            if (len(seen) < max(2, gap*.25) or seen[0] > gap*.35
                    or np.any(np.diff(seen) > 2) or arm[seen[0]] - arm[seen[-1]] < max(2, round(gap*.16))
                    or np.max(np.diff(arm[seen])) > 1 or arm[seen[-1]] > gap*.12):
                return None
        return [left, round(above), right, bottom]
    return None


def inner_tie(ink, previous, x, rows, gap):
    """Short ties engraved inside the space directly above/below a string.

    On lower strings the bow points down. Its tips sit in from the two
    stem centres, so a search starting half a space away misses the arc.
    """
    s = previous['string']
    row = rows[s-1]
    origin = (previous['bbox'][0]+previous['bbox'][2])/2
    distance = x-origin
    if gap < 10 or not 1.8*gap < distance < 4.95*gap:
        return False
    left, right = round(origin+.40*gap), round(x-.54*gap)
    dy = np.arange(max(1,round(.08*gap)),round(.59*gap)+1)
    ys = round(row) + (dy if s >= 4 else -dy)
    if left < 0 or right > ink.shape[1] or ys.min()<0 or ys.max()>=ink.shape[0]:
        return False
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink[ys,left:right],8)
    for idx,(a,b,w,h,_) in enumerate(stats[1:],1):
        tip1, tip2 = left+a-origin, x-(left+a+w-1)
        if (not .46*gap < w < 3.7*gap or not .21*gap < h < .58*gap
                or not .47*gap < tip1 < .94*gap or not .68*gap < tip2 < 1.32*gap):
            continue
        mask = labels[b:b+h,a:a+w] == idx
        if not mask.any(axis=0).all() or mask.sum(axis=0).max() > .31*gap:
            continue
        profile = (mask.argmax(axis=0)+h-1-mask[::-1].argmax(axis=0))*.5
        edge = max(1,w//10)
        start, end = np.median(profile[:edge]), np.median(profile[-edge:])
        crown = np.median(profile[w*2//5:w*3//5+1])
        if crown-max(start,end) < gap*.14 or abs(start-end) > gap*.15:
            continue
        curve = (start+end)*.5 + (crown-(start+end)*.5)*(1-np.linspace(-1,1,w)**2)
        if np.mean(abs(profile-curve)) < .10*gap and np.max(abs(np.diff(profile))) <= max(2,.18*gap):
            return True
    return False


def chord_arcs(ink, prior, x, rows, gap):
    """Stacked short ties on a closely spaced chord straddle adjacent lines.

    Require two diverging arms on each linked string and corroboration
    from both sides of the chord. Never extend the whole chord by default.
    """
    if len(prior['notes']) < 3 or not 1.32*gap < x-prior['x'] < 2*gap or gap<12:
        return set()
    result = set()
    for note in prior['notes']:
        s = note['string']
        if s in (1,6):
            continue
        direction = 1 if s<=3 else -1
        row = rows[s-1-direction]
        left,right = round(prior['x']+.14*gap),round(x+.04*gap)
        ys = np.rint(row+direction*np.arange(round(.08*gap),round(.47*gap))).astype(int)
        if ys.min()<0 or ys.max()>=len(ink) or right<=left:
            continue
        spans=[]
        for line in ink[ys,left:right]:
            pts = np.flatnonzero(line)
            if not len(pts) or len(pts) > gap*.78:
                continue
            if np.max(np.diff(pts),initial=0) > .15*gap:
                # A digit on the adjacent string can intrude from the left.
                # Keep the two strokes flanking the widest white space.
                parts = np.split(pts,np.flatnonzero(np.diff(pts)>1)+1)
                a,z = max(zip(parts,parts[1:]), key=lambda pair:pair[1][0]-pair[0][-1])
                spans.append((a[0],z[-1]))
        if len(spans)<max(2,round(.13*gap)):
            continue
        a,z = np.array(spans).T
        if (.35*gap < z[-1]-a[-1] < 1.7*gap and z[-1]-a[-1] > z[0]-a[0]+gap*.08
                and max(np.diff(a))<=1 and min(np.diff(z))>=-1 and abs(a[-1]+z[-1]-a[0]-z[0])<.25*gap):
            result.add(s)
    return result if len(result)>=2 and min(result)<=3<max(result) else set()


def continuation_events(ink, rows, gap, left, right, events, rhythm_at, unresolved=(), max_tie_width=2.5):
    low, high = round(rows[-1] + gap * .55), min(ink.shape[0], round(rows[-1] + gap * 4.5))
    if high <= low: return []
    mask = cv2.morphologyEx(ink[low:high, left:right], cv2.MORPH_OPEN, np.ones((max(2, round(gap * .8)), 1), np.uint8))
    heights = mask.sum(axis=0)
    columns = np.flatnonzero(heights >= gap * .78)
    groups = []
    for col in columns:
        if not groups or col - groups[-1][-1] > 2: groups.append([col])
        else: groups[-1].append(col)
    additions = []
    for group in groups:
        long = [c for c in group if heights[c] >= gap * 1.3]
        x = left + float(np.median(long or group))
        if any(not event.get('grace') and abs(event['x'] - x) < gap * .65 for event in events): continue
        # An unread fret on any string can own this stem. A tie must not
        # replace that missing note with a repeated pitch from another string.
        if any(item.get('category') != 'stem' and item['bbox'][0] - gap * .25 <= x <= item['bbox'][2] + gap * .25
               for item in unresolved): continue
        prior = max((e for e in [*events, *additions] if not e.get('grace') and 0 < x - e['x'] < gap * 6.5), key=lambda e:e['x'], default=None)
        if not prior or not prior['notes']: continue
        rhythm = rhythm_at(ink, x, rows, gap)
        if not rhythm or rhythm['duration'] <= 0: continue
        # A separated half-note stub is shorter than ordinary downstems.
        if not long and rhythm['denominator'] != 2: continue
        notes = []
        stacked = chord_arcs(ink,prior,x,rows,gap)
        for old in prior['notes']:
            if old.get('dead') or old.get('slide'): continue
            # Repeated blank stems can be spaced much farther apart than
            # the original fret and the first tie. Only follow that same
            # string and require a separate, nearly full-width arch.
            extended = x - prior['x'] >= gap * 5
            if extended and not old.get('inferredContinuation'): continue
            curve = short_tie(ink, old, x, rows, gap, 4.5 if extended else max_tie_width)
            if extended and curve and curve[2]-curve[0] < (x-prior['x'])*.55: continue
            if curve or old['string'] in stacked or (not extended and inner_tie(ink, old, x, rows, gap)):
                note = deepcopy(old)
                note.update(x=x, tie=True, inferredContinuation=True, bbox=[x-gap*.2, rows[old['string']-1]-gap*.3, x+gap*.2, rows[old['string']-1]+gap*.3],
                            linkEvidence={'state':'inferred','detail':'无品位符干与同弦短连接弧共同确定延音拍'})
                notes.append(note)
        if notes: additions.append({'x':x,'notes':notes,**rhythm})
    return additions
