"""Cross-check small raster playing marks against the selected attack columns."""
from collections import Counter
from copy import deepcopy
import re
from functools import lru_cache

import cv2
import numpy as np


@lru_cache(maxsize=1)
def _patterns():
    """Geometric prototypes in a square grid, independent of PDF resolution."""
    star, tap, down, up = [np.zeros((36, 36), np.uint8) for _ in range(4)]
    for a, b in [((18, 0), (18, 35)), ((1, 8), (34, 27)), ((1, 27), (34, 8))]:
        cv2.line(star, a, b, 255, 6)
    cv2.circle(tap, (18, 18), 16, 255, 3)
    cv2.line(tap, (9, 10), (27, 10), 255, 3)
    cv2.line(tap, (18, 10), (18, 29), 255, 3)
    down[:15] = down[:, :6] = down[:, -6:] = 255
    for start in (2, 33):
        cv2.line(up, (start, 0), (18, 35), 255, 5)
    return {k: cv2.resize(img, (18, 18), interpolation=cv2.INTER_AREA)
            for k, img in [('star', star), ('T', tap), ('down', down), ('up', up)]}


def _classify(mask, gap):
    h, w = np.array(mask.shape) / gap
    test = cv2.resize(mask.astype(np.uint8) * 255, (18, 18), interpolation=cv2.INTER_AREA)
    for key, template in _patterns().items():
        if key == 'star' and not (.54 < w < .88 and .56 < h < .93):
            continue
        if key == 'T' and not (.88 < w < 1.25 and .88 < h < 1.25 and abs(w - h) < .15):
            continue
        if key == 'down' and not (.68 < w < 1.03 and .73 < h < 1.08):
            continue
        if key == 'up' and not (.48 < w < .85 and 1.08 < h < 1.56):
            continue
        score = cv2.matchTemplate(test, template, cv2.TM_CCOEFF_NORMED)[0, 0]
        if score > (.65 if key == 'T' else .74):
            return key


def _marks(gray, rows, gap, left, right, beats, joint):
    # Both a high tapping T and a lower star can belong to one attack.
    # A joined standard staff has no TAB flags below it.
    for lo, hi in ((-4.18, -.34), (7.91, 9.22)):
        if joint and lo > 0:
            continue
        top = max(0, round(rows[0] + lo * gap))
        strip = gray[top:round(rows[0] + hi * gap), left:right]
        if not strip.size:
            continue
        _, labels, stats, _ = cv2.connectedComponentsWithStats((strip < 170).astype('uint8'), 8)
        for label, (x, y, w, h, _) in enumerate(stats[1:], 1):
            if not (.47 * gap < w < 1.26 * gap and .54 * gap < h < 1.56 * gap):
                continue
            cx = left + x + w / 2
            idx = min(range(len(beats)), key=lambda j: abs(beats[j]['x'] - cx))
            if abs(beats[idx]['x'] - cx) > .23 * gap:
                continue
            dy = (top + y + h / 2 - rows[0]) / gap
            mark = _classify(labels[y:y+h, x:x+w] == label, gap)
            if mark == 'star' and (-2.75 < dy < -.8 or 8.15 < dy < 8.9):
                yield idx, 'tap' if dy > 0 else 'slap'
            elif mark == 'T' and -3.7 < dy < -.95:
                yield idx, mark
            elif mark in ('down', 'up') and -3.7 < dy < -.88:
                yield idx, mark


def _shaft(gray, x, top, bottom, gap):
    """Check the arrowhead and the continuous wavy column, separate from a stem."""
    for delta in (.78, .94, 1.24):
        center = x - gap * delta
        l, r = round(center - .3 * gap), round(center + .3 * gap)
        if l < 0 or top < gap:
            continue
        head = gray[round(top - .68 * gap):round(top + .22 * gap), l:r] < 165
        shaft = gray[round(top + .25 * gap):round(bottom + .45 * gap), l:r] < 165
        if (not head.size or not shaft.size or head.any(axis=1).mean() < .83
                or head.sum(axis=1).max() < .37 * gap or shaft.any(axis=1).mean() < .97):
            continue
        widths = shaft.sum(axis=1)
        if .14 * gap < np.median(widths) < .36 * gap and np.std(shaft.argmax(axis=1)) > .052 * gap:
            return True
    return False


def _matching_harmonics(gray, row, gap, x, other):
    """Require the full marking and both variable digits to match at one offset."""
    top, bottom = round(row - .43 * gap), round(row + .43 * gap)
    left, right = round(x - .25 * gap), round(x + 2.35 * gap)
    step, slack = round(other - x), round(.17 * gap)
    if (top < 0 or bottom > len(gray) or min(left, left + step - slack) < 0
            or max(right, right + step + slack) > gray.shape[1]):
        return False
    source = gray[top:bottom, left:right]
    search = gray[top:bottom, left+step-slack:right+step+slack]
    # Align at subpixel precision before comparing small, antialiased digits.
    source, search = [cv2.resize(crop, None, fx=3, fy=1, interpolation=cv2.INTER_CUBIC)
                      for crop in (source, search)]
    scores = cv2.matchTemplate(search, source, cv2.TM_CCOEFF_NORMED)[0]
    start = int(np.argmax(scores))
    if scores[start] < .88:
        return False
    for a, b in ((0, .50), (1.65, 2.25)):
        lo, hi = round(a * gap * 3), round(b * gap * 3)
        digit = source[:, lo:hi]
        match = search[:, start+lo:start+hi]
        if (min(digit.std(), match.std()) < 35
                or cv2.matchTemplate(match, digit, cv2.TM_CCOEFF_NORMED)[0, 0] < .88):
            return False
    return True


def _repeated_harmonics(m, gray, rows, gap, scale):
    pairs = [(b['x'] * scale, n) for b in m['beats'] for n in b['notes']
             if n.get('harmonic', {}).get('type') == 'artificial' and not n.get('tie')
             and re.fullmatch(r'\d<\d\d>', n.get('raw', ''))]
    if len(pairs) < 5:
        return
    touch, count = Counter(n['harmonic']['touch'] for _, n in pairs).most_common(1)[0]
    if count != len(pairs) - 1:
        return
    x, target = next(p for p in pairs if p[1]['harmonic']['touch'] != touch)
    matches = {n['raw']: n for other, n in pairs if n['string'] == target['string']
               and n['harmonic']['touch'] == touch
               and _matching_harmonics(gray, rows[n['string']-1], gap, x, other)}
    if len(matches) == 1:
        ref = next(iter(matches.values()))
        target.update(raw=ref['raw'], fret=ref['fret'], harmonic=deepcopy(ref['harmonic']))


def _split_arrow(beat, ink, rows, gap, scale, read_glyph):
    """An arpeggio may be segmented as a leading 1 far left of aligned frets."""
    from tab_marks import centered_digit
    anchors = [(n['bbox'][0] + n['bbox'][2]) * scale / 2 for n in beat['notes']
               if re.fullmatch(r'\d', n.get('raw', '')) and not n.get('tie')]
    if len(anchors) < 2 or max(anchors) - min(anchors) > .20 * gap:
        return
    x = float(np.median(anchors))
    for n in beat['notes']:
        if not re.fullmatch(r'1\d', n.get('raw', '')) or n.get('tie') or n.get('harmonic'):
            continue
        left, _, right, _ = n['bbox']
        if (right - left) * scale < 1.3 * gap or abs(right * scale - x - .27 * gap) > .12 * gap:
            continue
        checks = [centered_digit(ink, rows[n['string']-1], x, gap, read_glyph, r)
                  for r in (.25, .28, .30)]
        digit = n['raw'][1]
        if sum(bool(c and c[0]['raw'] == digit and c[1] > .755) for c in checks) >= 2:
            n.update(raw=digit, fret=int(digit))
            n['bbox'][0] = (x - .27 * gap) / scale


def _check_open_fives(beat, variants, gray, rows, gap, scale):
    for n in beat['notes']:
        if n.get('raw') != '6' or n.get('tie') or n.get('harmonic'):
            continue
        if not any(t['string'] == n['string'] and t.get('raw') == '5'
                   for alt in variants for b in alt['beats'] if abs(b['x'] - beat['x']) * scale < .24 * gap
                   for t in b['notes']):
            continue
        x = (n['bbox'][0] + n['bbox'][2]) * scale / 2
        y = rows[n['string'] - 1]
        a = gray[round(y-.43*gap):round(y+.43*gap), round(x-.29*gap):round(x+.29*gap)] < 150
        yy, xx = np.where(a)
        if not len(yy) or np.ptp(yy) < .6 * gap:
            continue
        # The 5 has a flat cap, a gap below its right end and an open lower bowl.
        a = cv2.resize(a[yy.min():yy.max()+1, xx.min():xx.max()+1].astype('uint8'),
                       (10, 16), interpolation=cv2.INTER_NEAREST)
        if (a[:3].sum(axis=1).max() >= 7 and not a[3:5, 6:].any()
                and not a[9:12, :4].all(axis=0).any() and a[9:12, :4].sum() <= 2):
            n.update(raw='5', fret=5)


def _check_frets(m, variants, ink, gray, rows, gap, scale, read_glyph):
    """Use an alternate rendering only after checking the original pixels."""
    from tab_marks import centered_digit
    for beat in m['beats']:
        if not beat['duration'] or not beat['notes']:
            continue
        _check_open_fives(beat, variants, gray, rows, gap, scale)
        x = beat['x'] * scale
        strings = {n['string'] for n in beat['notes']}
        slide = any(n.get('slide') for n in beat['notes'])
        fragments = [u for u in m.get('unresolved', []) if u.get('string') and u.get('raw','').isdigit()
                     and len(u['raw']) >= 2 and abs(u['bbox'][2] * scale - x) < .75 * gap]
        top = min(strings | {u['string'] for u in fragments})
        arrow = ((fragments or len(strings) >= 3) and max(strings) - top >= 2 and
                 _shaft(gray, x, rows[top-1], rows[max(strings)-1], gap))
        # A wave can start one string below the highest sounding note.
        if not arrow and max(strings) - top >= 3 and any(
                re.fullmatch(r'1\d', n.get('raw', '')) and (n['bbox'][2]-n['bbox'][0])*scale > 1.3*gap
                for n in beat['notes']):
            arrow = _shaft(gray, x, rows[top], rows[max(strings)-1], gap)
        if arrow:
            _split_arrow(beat, ink, rows, gap, scale, read_glyph)
        if arrow and not fragments:
            beat.update(stroke='down', arpeggio=True)
            continue
        if not arrow and not slide:
            continue
        for alt in variants:
            if alt is m or alt.get('voices'):
                continue
            other = next((b for b in alt['beats'] if b['duration'] and abs(b['x'] * scale - x) < .24 * gap), None)
            if not other:
                continue
            for n in other['notes']:
                s = n['string']
                raw = n.get('raw', '')
                if not raw.isdigit() or raw == '1' or n.get('tie') or n.get('harmonic'):
                    continue
                old = next((t for t in beat['notes'] if t['string'] == s), None)
                if arrow:
                    if not any(u['string'] == s and u['raw'].endswith(raw) for u in fragments):
                        continue
                    if old and not (old.get('raw') == '1' + raw and (old['bbox'][2]-old['bbox'][0])*scale > 1.3*gap):
                        continue
                elif (old or s != max(strings) + 1 or len(raw) != 1 or
                      not any(t.get('slide') and t['string'] == s-1 for t in beat['notes'])):
                    continue
                row = rows[s-1]
                if len(raw) == 1:
                    candidates = [centered_digit(ink, row, cx, gap, read_glyph, radius)
                                  for cx in (x, other['x'] * scale) for radius in (.25, .28, .30)]
                    if sum(1 for v in candidates if v and v[0]['raw'] == raw and v[1] > .755) < 2:
                        continue
                else:
                    digits = [read_glyph(ink[round(row-.43*gap):round(row+.43*gap),
                                             round(x+(dx-.26)*gap):round(x+(dx+.26)*gap)])
                              for dx in (-.30, .30)]
                    if ''.join(t[0] for t in digits) != raw or min(t[1] for t in digits) < .77:
                        continue
                if old:
                    beat['notes'].remove(old)
                beat['notes'].append(deepcopy(n))
                strings.add(s)
        if arrow and len(strings) >= 2:
            beat.update(stroke='down', arpeggio=True)


def check_system(results, versions, gray, ink, staff, scale, read_glyph):
    gap = staff['gap'] * scale
    if gap < 12:
        return
    rows = [y * scale for y in staff['ys']]
    found = []
    for j, m in enumerate(results):
        joint = m.get('rhythmSource') == 'joint'
        if not joint and not m.get('voices'):
            _repeated_harmonics(m, gray, rows, gap, scale)
            _check_frets(m, [v[j] for v in versions], ink, gray, rows, gap, scale, read_glyph)
        pairs = [b for b in m['beats'] if b['duration']]
        if not pairs:
            continue
        left, right = round(m['bbox'][0] * scale), round(m['bbox'][2] * scale)
        for k, mark in _marks(gray, rows, gap, left, right, [dict(x=b['x'] * scale) for b in pairs], joint):
            found.append((pairs[k], mark))
    stars = sum(mark in ('tap', 'slap') for _, mark in found)
    for beat, mark in found:
        if mark in ('tap', 'slap'):
            if stars >= 2 or beat.get('stroke'):
                beat.setdefault('percussion', mark)
        elif mark == 'T' and any(not n.get('dead') and not n.get('tie') for n in beat['notes']):
            beat['tapping'] = True
        elif mark in ('up', 'down') and sum(not n.get('tie') for n in beat['notes']) >= 2:
            beat.setdefault('stroke', mark)
