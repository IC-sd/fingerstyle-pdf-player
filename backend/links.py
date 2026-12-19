"""Resolve visible tie paths, including paired continuations at staff/page edges."""
from collections import OrderedDict
from copy import deepcopy
import math

import cv2
import fitz
import numpy as np

from recognition_evidence import has_tie_arc, measure_evidence, refresh_artificial_harmonic_issues
from tuning import evidence


class PageEvidence:
    def __init__(self, pdf):
        self.pdf, self.cache = pdf, OrderedDict()

    def get(self, index):
        if index not in self.cache:
            page = self.pdf[index]
            scale = min(3, 3200 / page.rect.width, (16_000_000 / (page.rect.width * page.rect.height)) ** .5)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
            ink = (np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 200).astype(np.uint8)
            self.cache[index] = {'ink': ink, 'scale': scale, 'drawings': page.get_drawings()}
            while len(self.cache) > 2: self.cache.popitem(last=False)
        self.cache.move_to_end(index)
        return self.cache[index]


def vector_half_arc(drawings, note, geometry, side):
    gap = (geometry['lines'][-1] - geometry['lines'][0]) / 5
    y = (note['bbox'][1] + note['bbox'][3]) / 2
    for drawing in drawings:
        for item in drawing['items']:
            if item[0] != 'c': continue
            a, b = sorted((item[1], item[4]), key=lambda p: p.x)
            near, edge = (a, b) if side == 'out' else (b, a)
            boundary = geometry['right'] if side == 'out' else geometry['left']
            tolerance = gap * (1 if side == 'out' else 3)
            if not (note['bbox'][0] - gap * .5 <= near.x <= note['bbox'][2] + gap * .5
                    and abs(edge.x - boundary) < tolerance and b.x - a.x > gap
                    and abs(near.y - y) < gap * 1.2 and abs(edge.y - y) < gap * 1.5): continue
            controls = item[2:4]
            if any(gap * .15 < abs(p.y - near.y) < gap * 1.7 for p in controls): return True
    return False


def raster_arc(ink, scale, previous, current, geometry, half=None, endpoints=None):
    gap = (geometry['lines'][-1] - geometry['lines'][0]) / 5
    y = geometry['lines'][current['string'] - 1]
    x0 = (previous['bbox'][0] + previous['bbox'][2]) / 2
    x1 = (current['bbox'][0] + current['bbox'][2]) / 2
    if half == 'out': x1 = geometry['right'] - gap * .1
    if half == 'in': x0 = geometry['left'] + gap * .15
    if endpoints is not None:
        x0, x1 = endpoints
    if x1 - x0 < gap * 1.1: return False
    # Avoid interpolation through digit bodies and use off-staff ink only.
    t = np.linspace(.13, .87, max(18, min(80, round((x1 - x0) * scale / 2))))
    xs = np.rint((x0 + (x1 - x0) * t) * scale).astype(int)
    if xs.min() < 0 or xs.max() >= ink.shape[1]: return False
    shape = np.sin(t * math.pi / 2) if half == 'out' else np.cos(t * math.pi / 2) if half == 'in' else 4 * t * (1 - t)
    radius = max(1, round(gap * scale * .09))
    for sign in (-1, 1):
        for height in (.25, .35, .45, .55, .7, .85):
            for offset in (-.16, 0, .16):
                ys_float = (y + gap * (offset + sign * height * shape)) * scale
                # A staff line cannot serve as evidence for the middle of a tie.
                distances = np.min(np.abs(ys_float[:, None] - np.asarray(geometry['lines'])[None] * scale), axis=1)
                valid = distances > max(1, gap * scale * .12)
                if valid.mean() < .7: continue
                ys = np.rint(ys_float).astype(int)
                if ys.min() - radius < 0 or ys.max() + radius >= ink.shape[0]: continue
                offsets = sorted(range(-radius, radius + 1), key=abs)
                samples = np.stack([ink[ys + delta, xs] for delta in offsets])
                hits = np.max(samples, axis=0).astype(bool) & valid
                if hits.mean() >= .8 and hits[:len(hits)//3].mean() >= .7 and hits[-len(hits)//3:].mean() >= .7:
                    observed = (ys + np.asarray(offsets)[samples.argmax(axis=0)])[hits]
                    if len(observed) < 12 or np.abs(np.diff(observed)).max(initial=0) > max(2, gap * scale * .28): continue
                    quarter = max(2, len(observed) // 4)
                    first, last = np.median(observed[:quarter]), np.median(observed[-quarter:])
                    if half:
                        if abs(last - first) >= max(1, gap * scale * .16): return True
                    else:
                        middle = np.median(observed[len(observed) * 3 // 8:len(observed) * 5 // 8])
                        # A straight beam can lie inside a wide template tube.
                        # Require actual ink to rise/fall on both sides.
                        if (first - middle) * (last - middle) > 0 and min(abs(first - middle), abs(last - middle)) >= max(1, gap * scale * .12):
                            return True
    return False


def parenthesis_bridge(pages, origin, measure, old, note, same_staff):
    """GP stops a tie before the opening parenthesis, not at the fret centre.

    At a line break the two halves can be printed as two complete little
    arches. Require both of them so a lone parenthesis stays reviewable.
    """
    def arch(bar, start, end):
        page = pages.get(bar['page'])
        return raster_arc(page['ink'], page['scale'], old, note, bar['staffGeometry'], endpoints=(start,end))
    geometry = origin['staffGeometry']
    gap = (geometry['lines'][-1]-geometry['lines'][0])/5
    lines = measure['staffGeometry']['lines']
    step = (lines[-1]-lines[0])/5
    start = (old['bbox'][0]+old['bbox'][2])/2 + .6*gap
    stop = note['bbox'][0] - .35*step
    if same_staff:
        return arch(measure, start, stop)
    return (arch(origin, start, geometry['right']-.1*gap)
            and arch(measure, stop-1.55*step, stop))


def _geometry(measure):
    return measure.get('staffGeometry')


def _clear_pending(measure, note):
    pending = [u for u in measure.get('unresolved', []) if u.get('category') == 'link'
               and u.get('string') == note['string'] and all(abs(a - b) < 1 for a, b in zip(u['bbox'], note['bbox']))]
    removed = {u['detail'] for u in pending}
    measure['unresolved'] = [u for u in measure.get('unresolved', []) if u not in pending]
    still_pending = {u['detail'] for u in measure['unresolved']}
    measure['issues'] = [issue for issue in measure['issues'] if issue not in removed or issue in still_pending]


def _whole_bar_hold(measure, beat, verified, page):
    """A sole parenthesized chord with actual incoming ties and no rhythm stem.

    GP suppresses the repeated whole-note oval for this notation. Require every
    string's visible tie, not just parentheses or a missing duration. This is
    the full-bar continuation convention also handled by PDF-to-GP5.
    """
    optical = measure.get('source') == 'optical'
    if (measure.get('source') not in ('vector', 'optical') or measure.get('voices') or measure.get('pickup')
            or len(measure['beats']) != 1 or beat['duration'] != 0 or beat['offset'] != 0
            or not beat['notes'] or any(not optical or u.get('string') for u in measure.get('unresolved', []))
            or not all(n.get('parenthesized') and n.get('tie') and n['string'] in verified for n in beat['notes'])):
        return False
    geometry = _geometry(measure)
    if not geometry:
        return False
    top, bottom = geometry['lines'][0], geometry['lines'][-1]
    gap = (bottom - top) / 5
    left, _, right, _ = measure['bbox']
    if optical:
        scale = page['scale']
        if measure.get('rhythmSource') != 'tab' or right-left < gap*6:
            return False
        # Require a completely clear rhythm lane, including short stubs.
        zone = page['ink'][round((bottom+gap*.58)*scale):round((bottom+gap*3)*scale),
                           round((left+gap*.3)*scale):round((right-gap*.3)*scale)]
        if not zone.size or zone.sum(axis=0).max() >= gap*scale*.42:
            return False
    # A half-note stub, ordinary stem or printed rest precludes this rule.
    for drawing in page['drawings']:
        for item in drawing['items']:
            if item[0] != 'l': continue
            a, b = item[1:3]
            lo, hi = sorted((a.y, b.y))
            if (left + gap*.2 < (a.x+b.x)/2 < right - gap*.2
                    and abs(a.x-b.x) < gap*.05 and hi-lo > gap*.4
                    and (bottom+gap*.2 < hi < bottom+gap*4 or top-gap*4 < lo < top-gap*.2)):
                return False
    if any(('休止' in issue or '连音组' in issue) and '时值合计' not in issue for issue in measure['issues']):
        return False
    expected = measure['meter'][0] * 4 / measure['meter'][1]
    value = next(({'duration': expected, 'denominator': denominator, 'dots': dots, 'dotted': dots > 0}
                  for denominator in (1, 2, 4, 8, 16, 32, 64) for dots in range(4)
                  if abs(4/denominator * (2-2**-dots)-expected) < 1e-6), None)
    if value is None:
        return False
    beat.update(value)
    beat['rhythmEvidence'] = evidence('inferred' if optical else 'explicit', '全小节括号延音和弦，逐弦连接弧及无符干记法确定持续整小节')
    measure['rhythmRecovery'] = {'method': 'full-bar-tie', 'upstream': 'PDF-to-GP5 full-bar continuation convention',
                                 'scales': [], 'before': [[0]]}
    measure['issues'] = [issue for issue in measure['issues']
                         if '未找到可识别的节奏符干' not in issue and '时值合计' not in issue
                         and '符干/符梁' not in issue and issue != '人工泛音触点未恢复，请核对']
    return True


def resolve_document_links(document, pdf, eligible_ids=None):
    pages, previous, base, capo = PageEvidence(pdf), {}, 0, document.get('capo', 0)
    for measure_index, measure in enumerate(document['measures']):
        if measure.get('capo', capo) != capo:
            previous.clear(); capo = measure['capo']
        allowed = not measure['confirmed'] and measure.get('source') in ('vector', 'optical') and (eligible_ids is None or measure['id'] in eligible_ids)
        for voice_index, voice in enumerate([measure['beats'], *measure.get('voices', [])]):
            for beat in voice:
                start = base + beat['offset']
                verified = set()
                if not beat['notes']:
                    previous = {key: value for key, value in previous.items() if key[0] != voice_index}
                for note in beat['notes']:
                    key = voice_index, note['string']
                    prior = previous.get(key)
                    if allowed and prior and (not note.get('tie') or note.get('parenthesized')) and not note.get('dead') and not prior['beat'].get('hammerToNext'):
                        old = prior['note']; origin = prior['measure']
                        adjacent = abs(prior['end'] - start) < .000001
                        inherit_harmonic = note.get('parenthesized') and not note.get('harmonic') and old.get('harmonic')
                        same_pitch = old['fret'] == note['fret'] and (old.get('harmonic') == note.get('harmonic') or inherit_harmonic) and not old.get('dead')
                        geometry, old_geometry = _geometry(measure), _geometry(origin)
                        same_staff = (origin['page'], origin['staff']) == (measure['page'], measure['staff'])
                        at_next_bar = measure_index == prior['index'] + 1
                        linked = False
                        # Some dual-staff engravings put the tie on the
                        # standard staff only. Require matching, fully
                        # parenthesized incoming chords across the barline.
                        if (same_pitch and adjacent and at_next_bar and len(beat['notes']) >= 2
                                and measure.get('rhythmSource') == origin.get('rhythmSource') == 'joint'
                                and all(n.get('parenthesized') for n in beat['notes'])
                                and all(not n.get('dead') for n in prior['beat']['notes'])
                                and sorted((n['string'], n['fret']) for n in beat['notes']) ==
                                    sorted((n['string'], n['fret']) for n in prior['beat']['notes'])):
                            note.update(tie=True, linkEvidence=evidence('inferred', '跨小节同弦同品的整组括号和弦，按延音试听', note.get('raw')))
                            _clear_pending(measure, note)
                        if same_pitch and adjacent and geometry and old_geometry and (same_staff or at_next_bar):
                            current_page = pages.get(measure['page'])
                            if same_staff:
                                if measure.get('source') == origin.get('source') == 'vector':
                                    linked = has_tie_arc(current_page['drawings'], old, note, (geometry['lines'][-1] - geometry['lines'][0]) / 5)
                                else:
                                    linked = raster_arc(current_page['ink'], current_page['scale'], old, note, geometry)
                                    if not linked and note.get('parenthesized') and old.get('bbox'):
                                        from continuations import short_tie
                                        scale = current_page['scale']
                                        rows = [y * scale for y in geometry['lines']]
                                        prev = dict(old, bbox=[v * scale for v in old['bbox']])
                                        linked = short_tie(current_page['ink'], prev, beat['x']*scale, rows, (rows[-1]-rows[0])/5)
                            else:
                                old_page = pages.get(origin['page'])
                                outgoing = vector_half_arc(old_page['drawings'], old, old_geometry, 'out') if origin.get('source') == 'vector' else raster_arc(old_page['ink'], old_page['scale'], old, old, old_geometry, 'out')
                                incoming = vector_half_arc(current_page['drawings'], note, geometry, 'in') if measure.get('source') == 'vector' else raster_arc(current_page['ink'], current_page['scale'], note, note, geometry, 'in')
                                linked = outgoing and incoming
                            if (not linked and at_next_bar and note.get('parenthesized')
                                    and measure.get('rhythmSource') == origin.get('rhythmSource') == 'tab'):
                                linked = parenthesis_bridge(pages, origin, measure, old, note, same_staff)
                        if linked:
                            verified.add(note['string'])
                            if inherit_harmonic:
                                note['harmonic'] = deepcopy(old['harmonic'])
                            note['tie'] = True
                            note['linkEvidence'] = evidence('explicit' if measure.get('source') == origin.get('source') == 'vector' else 'inferred',
                                                           '同弦同品及连接弧确定延音' if same_staff else '同弦同品及行末、行首连接弧共同确定延音', note.get('raw'))
                            _clear_pending(measure, note)
                    previous[key] = {'note': note, 'measure': measure, 'index': measure_index, 'end': start + beat['duration'], 'beat': beat}
                if allowed:
                    refresh_artificial_harmonic_issues(measure)
                if allowed and verified and _whole_bar_hold(measure, beat, verified, pages.get(measure['page'])):
                    for note in beat['notes']:
                        previous[(voice_index, note['string'])]['end'] = start + beat['duration']
        if allowed:
            if measure.get('source') == 'vector': measure['status'] = 'review' if measure['issues'] or measure.get('unresolved') else 'ready'
            measure['evidence'] = measure_evidence(measure, measure.get('source'))
        lengths = [sum(b['duration'] for b in voice) for voice in [measure['beats'], *measure.get('voices', [])]]
        base += max(lengths, default=0) if measure.get('pickup') else measure['meter'][0] * 4 / measure['meter'][1]
