"""Read GP performance marks independently of the fret text and rhythm layer."""
from collections import defaultdict


def _center(box):
    a, b, c, d = box
    return (a + c) / 2, (b + d) / 2


def _symbols(spans, drawings, rows, gap):
    # A text span can contain several stars separated by entire beats.
    codes = {'\ue842': 'star', '\ue610': 'down', '\ue612': 'up',
             '\ueaaa': 'curl', '\ueaae': 'waveDown', '\ueaaf': 'waveUp',
             '\ueb78': 'arrowDown', '\ueb7c': 'arrowUp'}
    for span in spans:
        text = span['text'].strip()
        if text in ('TH', '½'):
            x, y = _center(span['bbox'])
            yield text, x, (y - rows[0]) / gap
        for char in span.get('chars', []):
            if char['c'] in codes:
                x, y = _center(char['bbox'])
                yield codes[char['c']], x, (y - rows[0]) / gap

    # Outlined GP exports have no character codes. Check the path topology
    # as well as the size, so an ordinary digit or text asterisk cannot match.
    shapes = {'llccccllccllccccllccccllccllcccc': ('star', .72, .75),
              'clclclcclclclcl': ('down', .83, .85),
              'cllclcllclcclc': ('up', .66, 1.32)}
    for path in drawings:
        if path.get('type') != 'f' or len(path['items']) not in (14, 15, 32):
            continue
        shape = shapes.get(''.join(t[0] for t in path['items']))
        if not shape:
            continue
        symbol, w, h = shape
        box = path['rect']
        if abs(box.width / gap - w) < .07 and abs(box.height / gap - h) < .07:
            x, y = _center(box)
            yield symbol, x, (y - rows[0]) / gap


def _bend_release(beats, symbols, drawings, rows, gap):
    # The pair of arrows is also used for brush direction. A half-step
    # release needs the fraction and two independent curved strokes.
    curves = [d['items'][0] for d in drawings if len(d['items']) == 1
              and d['items'][0][0] == 'c' and 1.6 * gap < d['rect'].height < 2.3 * gap]
    for mark, x, y in symbols:
        if mark != '½' or not -3.3 < y < -.8:
            continue
        rise = next((c for c in curves if abs(c[-1].x - x) < .15 * gap
                     and c[1].x < x and c[1].y > c[-1].y), None)
        fall = next((c for c in curves if abs(c[1].x - x) < .15 * gap
                     and c[-1].x > x and c[1].y < c[-1].y), None)
        if not rise or not fall or abs(rise[-1].y - fall[1].y) > .8 * gap:
            continue
        for beat in beats:
            if not .22 * gap < rise[1].x - beat['x'] < .8 * gap:
                continue
            for note in beat['notes']:
                if (not any(note.get(k) for k in ('dead', 'slide', 'tie', 'harmonic'))
                        and abs(rows[note['string'] - 1] - rise[1].y - .31 * gap) < .17 * gap):
                    note['bendRelease'] = True


def read_vector_techniques(measures, spans, drawings, rows, gap):
    beats = [b for m in measures for b in m['beats'] if b['duration'] and not b.get('grace')]
    if not beats:
        return
    symbols = list(_symbols(spans, drawings, rows, gap))
    curls = defaultdict(list)
    arrows = []
    for mark, x, y in symbols:
        if mark == 'curl':
            curls[round(x / gap, 1)].append(y)
            continue
        if mark.startswith(('arrow', 'wave')):
            arrows.append((mark, x, y))
            continue
        beat = min(beats, key=lambda b: abs(b['x'] - x))
        if abs(beat['x'] - x) > .23 * gap:
            continue
        if mark == 'star':
            if -2.65 < y < -.48:
                beat['percussion'] = 'slap'
            elif 8.05 < y < 9.15:
                beat['percussion'] = 'tap'
        elif mark in ('up', 'down') and -4 < y < -.5:
            if sum(not n.get('tie') for n in beat['notes']) >= 2:
                beat['stroke'] = mark
        elif mark == 'TH' and -3.7 < y < -.5:
            for note in beat['notes']:
                harmonic = note.get('harmonic')
                if harmonic and harmonic['type'] == 'artificial':
                    harmonic['type'] = 'tap'

    for mark, x, y in arrows:
        beat = next((b for b in beats if .64 * gap < b['x'] - x < 1.12 * gap), None)
        if not beat:
            continue
        strings = [n['string'] for n in beat['notes'] if not n.get('tie')]
        if len(strings) < 2:
            continue
        down = mark.endswith('Down')
        top, bottom = min(strings) - 1, max(strings) - 1
        if mark.startswith('wave'):
            parts = [z for k, values in curls.items() if abs(k - x / gap) < .14
                     for z in values if top - .9 < z < bottom + 1.25]
            if len(parts) >= 2 and max(parts) - min(parts) > .5:
                beat.update(stroke='down' if down else 'up', arpeggio=True)
        elif abs(y - (top - .5 if down else bottom + 1.3)) < .35:
            # Require the straight shaft at the left of the strummed chord.
            if any(len(d['items']) == 1 and d['items'][0][0] == 'l'
                   and d['rect'].width < .08 * gap and abs(d['rect'].x0 - x) < .13 * gap
                   and d['rect'].y0 < rows[top] + .45 * gap
                   and d['rect'].y1 > rows[bottom] - .45 * gap for d in drawings):
                beat['stroke'] = 'down' if down else 'up'
    if any(mark == '½' for mark, _, _ in symbols):
        _bend_release(beats, symbols, drawings, rows, gap)
