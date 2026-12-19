"""Local six-line TAB OCR: font templates, string geometry and rhythm ink.

Produces drafts requiring a human check. No inference confidence is treated as
proof of musical correctness. Source pages are only rasterized/read.
"""
from functools import lru_cache
from pathlib import Path
import re

import cv2
import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from symbols import dot_count, rest_events
from tuning import evidence
from recognition_evidence import measure_evidence


def normalized(mask):
    ys, xs = np.where(mask > 0)
    if not len(xs): return np.zeros((32, 24), dtype=np.float32)
    cut = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    scale = min(28 / cut.shape[0], 20 / cut.shape[1])
    small = cv2.resize(cut.astype(np.float32), (max(1, round(cut.shape[1] * scale)), max(1, round(cut.shape[0] * scale))))
    out = np.zeros((32, 24), dtype=np.float32)
    y, x = (32 - small.shape[0]) // 2, (24 - small.shape[1]) // 2
    out[y:y + small.shape[0], x:x + small.shape[1]] = small
    return out


@lru_cache(maxsize=1)
def templates():
    fonts = []
    for name in ('arial.ttf', 'times.ttf', 'calibri.ttf', 'tahoma.ttf', 'segoeui.ttf', 'cambria.ttc', 'verdana.ttf'):
        path = Path('C:/Windows/Fonts') / name
        if path.exists(): fonts.append(ImageFont.truetype(str(path), 42))
    if not fonts: fonts = [ImageFont.load_default(size=42)]
    names, bank = [], []
    for font in fonts:
        for char in '0123456789x<>()':
            image = Image.new('L', (100, 100))
            ImageDraw.Draw(image).text((15, 10), char, font=font, fill=255)
            mask = normalized((np.asarray(image) > 100).astype(np.uint8))
            for dy, dx in ((0, 0), (0, 1), (0, -1), (1, 0), (-1, 0)):
                names.append(char)
                bank.append(np.roll(mask, (dy, dx), axis=(0, 1)))
    matrix = np.stack(bank)
    return names, matrix, matrix.sum(axis=(1, 2))


@lru_cache(maxsize=4096)
def score_glyph(raw):
    sample = np.frombuffer(raw, np.float32).reshape(32, 24)
    names, bank, sums = templates()
    values = 2 * np.minimum(sample[None], bank).sum(axis=(1, 2)) / (sample.sum() + sums + 1e-5)
    scores = {char: float(values[[i for i, name in enumerate(names) if name == char]].max()) for char in set(names)}
    best = sorted(scores, key=scores.get, reverse=True)
    return best[0], scores[best[0]], scores[best[0]] - scores[best[1]]


def read_glyph(mask):
    return score_glyph(normalized(mask).tobytes())


def separate_digit_curve(mask, gap):
    """Recover a digit whose upper edge touches a thin tie/slur.

    Like PDF-to-GP5's removal of attached stems before digit OCR, separate
    notation ink before classifying the fret. Only an upper, thin extension
    and a strongly recognized full-height digit qualify. Do not split ordinary
    multi-digit frets, parentheses, or a component made solely of an arc.
    Returns the digit's horizontal crop and its classifier result.
    """
    height, width = mask.shape
    if not gap * .55 <= height <= gap * 1.05 or width < height * .9:
        return None
    candidates = []
    for side in ('left', 'right'):
        for cut in range(max(2, round(height * .35)), min(width - 2, round(height * .85)) + 1):
            digit = mask[:, :cut] if side == 'left' else mask[:, -cut:]
            tail = mask[:, cut:] if side == 'left' else mask[:, :-cut]
            ys, _ = np.where(tail)
            if (tail.shape[1] < gap * .4 or not len(ys)
                    or tail.sum(axis=0).max() > max(2, gap * .22)
                    or ys.max() >= height * .55):
                continue
            occupied = np.where(digit)[0]
            if not len(occupied) or occupied.max() - occupied.min() + 1 < height * .8:
                continue
            char, score, margin = read_glyph(digit)
            # A detached stem with an upper arc can look exactly like "1".
            # Its geometry cannot establish a fret, so leave it unresolved.
            if char not in '023456789' or score < .78 or margin < .04:
                continue
            candidates.append((score, margin, char, 0 if side == 'left' else width-cut, cut))
    if not candidates or len({c[2] for c in candidates}) != 1:
        return None
    score, margin, char, start, width = max(candidates)
    return start, width, (char, score, margin)


def separate_digit_staff(mask, gap, staff_row):
    """Separate a short staff-line overhang attached through a fret digit.

    Long horizontal-line removal leaves fragments between nearby symbols.
    Require the tail to lie on the known string row and a full-height digit
    to remain after cropping. A weak classifier result alone cannot add a fret.
    """
    height, width = mask.shape
    if not gap*.55 <= height <= gap*1.05 or width < height*.85:
        return None
    candidates = []
    for side in ('left', 'right'):
        for cut in range(max(2, round(height*.35)), min(width-2, round(height*.85))+1):
            digit = mask[:, :cut] if side == 'left' else mask[:, -cut:]
            tail = mask[:, cut:] if side == 'left' else mask[:, :-cut]
            ys, _ = np.where(tail)
            if (tail.shape[1] < gap*.15 or not len(ys)
                    or np.max(np.abs(ys-staff_row)) > max(1, gap*.08)
                    or tail.sum(axis=0).max() > max(2, gap*.15)):
                continue
            occupied = np.where(digit)[0]
            if not len(occupied) or occupied.max()-occupied.min()+1 < height*.9:
                continue
            char, score, margin = read_glyph(digit)
            if char not in '023456789' or score < .78 or margin < .06:
                continue
            candidates.append((score, margin, char, 0 if side == 'left' else width-cut, cut))
    if not candidates or len({candidate[2] for candidate in candidates}) != 1:
        return None
    score, margin, char, start, width = max(candidates)
    return start, width, (char, score, margin)


@lru_cache(maxsize=1)
def fret_templates():
    names, bank, aspects = [], [], []
    for name in ('arial.ttf', 'times.ttf', 'calibri.ttf', 'tahoma.ttf', 'segoeui.ttf', 'cambria.ttc', 'verdana.ttf'):
        path = Path('C:/Windows/Fonts') / name
        if not path.exists(): continue
        font = ImageFont.truetype(str(path), 42)
        for fret in range(25):
            for token in (str(fret), f'({fret})'):
                image = Image.new('L', (160, 100))
                ImageDraw.Draw(image).text((12, 10), token, font=font, fill=255)
                mask = (np.asarray(image) > 100).astype(np.uint8)
                ys, xs = np.where(mask)
                names.append(token); bank.append(normalized(mask)); aspects.append((xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1))
    matrix = np.stack(bank)
    return names, matrix, matrix.sum(axis=(1, 2)), np.asarray(aspects)


def parenthesis_words(components, labels, gap, left, top, string, joint=False):
    # A right parenthesis can be clipped to "1" by the string crop. The
    # facing arcs still widen at both ends, unlike two successive digits.
    ordered = sorted(components, key=lambda c: c[1])
    candidates = []
    consumed = set()
    def bracket(c, direction):
        label, x, y, w, h = c
        if not (.12*gap < w < .4*gap and .76*gap < h < 1.05*gap):
            return False
        box = labels[y:y+h,x:x+w] == label
        def middle(part):
            xs = np.where(part)[1]
            return float(xs.mean()) if len(xs) else 0
        mid = middle(box[h//3:2*h//3])
        return ((middle(box[:max(1,h//5)])-mid)*direction > .06*gap
                and (middle(box[-max(1,h//5):])-mid)*direction > .01*gap)
    for a,d,b in zip(ordered,ordered[1:],ordered[2:]):
        if (a[0] in consumed or not .76*gap < b[1]-a[1] < 1.25*gap
                or not bracket(a,1) or not bracket(b,-1)):
            continue
        label,x,y,w,h = d
        if not gap*.6 < h < gap*.98 or abs(x+w/2-(a[1]+b[1]+b[3])/2) > .1*gap:
            continue
        digit, confidence, _ = read_glyph(labels[y:y+h,x:x+w] == label)
        if not digit.isdigit() or confidence < .7:
            continue
        raw = '('+digit+')'
        candidates.append(dict(string=string, x=left+x+w/2, fret=int(digit), raw=raw,
                               bbox=[left+a[1],top+y,left+b[1]+b[3],top+y+h], parenthesized=True,
                               linkEvidence=evidence('inferred','两侧括号及中间品位已分离，延音需核对',raw)))
        consumed.update((a[0],d[0],b[0]))
    groups = []
    for component in ordered:
        if component[0] in consumed: continue
        _, x, _, w, _ = component
        if not groups or x - (groups[-1][-1][1] + groups[-1][-1][3]) > gap * .3: groups.append([component])
        else: groups[-1].append(component)
    for group in groups:
        if len(group) < 2: continue
        x0, x1 = min(c[1] for c in group), max(c[1] + c[3] for c in group)
        y0, y1 = min(c[2] for c in group), max(c[2] + c[4] for c in group)
        if not .65 < (x1 - x0) / (y1 - y0) < 2.5: continue
        if not any(c[3] < gap * .24 and c[4] > gap * .55 for c in group): continue
        mask = np.isin(labels[y0:y1, x0:x1], [c[0] for c in group]).astype(np.uint8)
        sample = normalized(mask)
        names, bank, sums, aspects = fret_templates()
        scores = 2 * np.minimum(sample[None], bank).sum(axis=(1, 2)) / (sample.sum() + sums + 1e-5)
        scores -= np.minimum(.25, np.abs(np.log(aspects / (mask.shape[1] / mask.shape[0]))) * .12)
        plain = max(float(v) for name, v in zip(names, scores) if not name.startswith('('))
        best = max((float(v), name) for name, v in zip(names, scores) if name.startswith('('))
        if joint and len(group)==3 and all(c[3] <= gap*.33 and c[4] >= gap*.7 for c in (group[0], group[2])):
            # The tails of the parentheses often extend beyond the string
            # band. Classify the central digit independently of the tails.
            label, x, y, w, h = group[1]
            char, score, _ = read_glyph(labels[y:y+h,x:x+w] == label)
            if char.isdigit() and score >= .61 and w >= gap*.3:
                best = (1., '('+char+')')
        if best[0] < .66 or best[0] - plain < .025: continue
        box = [left + x0, top + y0, left + x1, top + y1]
        candidates.append({'string': string, 'x': (box[0] + box[2]) / 2, 'bbox': box, 'raw': best[1],
                           'fret': int(best[1][1:-1]), 'parenthesized': True,
                           'linkEvidence': evidence('inferred', '整体括号数字模板形成的草稿，请核对连接弧', best[1])})
    return candidates


def split_harmonic_groups(groups):
    """Adjacent frets can touch an AH annotation; '>' terminates one token."""
    result = []
    for group in groups:
        if not any(g['char'] == '<' for g in group):
            result.append(group)
            continue
        start = 0
        for index, glyph in enumerate(group):
            if glyph['char'] == '>':
                result.append(group[start:index + 1])
                start = index + 1
        if start < len(group): result.append(group[start:])
    return result


def clipped_stem_fragment(mask, ink, x, y, row, gap, band_bottom):
    """A string-band crop must not turn a continuing stem into fret 1.

    Require a narrow, straight core which reaches the crop's lower edge and
    continues beyond it. A real digit's head, hook or base outside the string
    line is positive shape evidence and prevents this rejection, including
    when a short notation stem is attached to the digit.
    """
    height, width = mask.shape
    if height >= gap*.68 and y+height >= band_bottom-1:
        # A horizontal remnant may make a thin stem appear much wider.
        # Inspect ink off the known string and follow it beyond this crop.
        outside = mask[np.abs(np.arange(height)+y-row) > max(1,gap*.09)]
        cols = np.flatnonzero(outside.any(axis=0))
        if (len(cols) and cols[-1]-cols[0]+1 <= max(3,gap*.21)
                and outside.any(axis=1).mean() > .89
                and (width > gap*.35 or outside[:,cols].mean(axis=0).min() >= .55)):
            strip = ink[band_bottom:band_bottom+round(.48*gap),x+cols[0]:x+cols[-1]+1]
            if len(strip) >= gap*.4 and strip.any(axis=1).mean() > .9:
                return True
    if (height < gap*.55 or width/height > .35 or width > gap*.26
            or y+height < band_bottom-1):
        return False
    core = np.where(mask.sum(axis=0) >= height*.85)[0]
    if not len(core) or core[-1]-core[0]+1 > max(2, round(gap*.16)):
        return False
    outside = mask.copy()
    outside[:, core[0]:core[-1]+1] = 0
    # Staff-line residue can give an otherwise plain stem a false serif.
    string_top = max(0, round(row-y-gap*.12))
    string_bottom = min(height, round(row-y+gap*.12)+1)
    outside[string_top:string_bottom] = 0
    if outside.any():
        return False
    below = ink[y+height:min(ink.shape[0], y+height+round(gap*.85)),
                max(0, x+core[0]-1):min(ink.shape[1], x+core[-1]+2)]
    return bool(len(below) >= gap*.8 and np.any(below, axis=1).mean() >= .9)


def slide_direction(mask, staff_y, gap):
    """Read one diagonal stroke through the string, ignoring horizontal ink."""
    h, w = mask.shape
    if not (.35*gap <= h <= .85*gap and .2*gap <= w <= 1.4*gap): return 0
    centers, rows = [], []
    for y, line in enumerate(mask):
        if abs(y-staff_y) <= max(1, gap*.08): continue
        xs = np.flatnonzero(line)
        if not len(xs): continue
        if xs[-1]-xs[0]+1 > max(3, gap*.30): return 0
        rows.append(y)
        centers.append((xs[0]+xs[-1])/2)
    if len(rows) < 4 or max(rows)-min(rows) < .32*gap: return 0
    slope, intercept = np.polyfit(rows, centers, 1)
    if not .32 <= abs(slope) <= 1.8 or np.max(np.abs(np.array(centers)-(slope*np.array(rows)+intercept))) > max(1,gap*.07):
        return 0
    return 1 if slope < 0 else -1


def staff_without_lines(ink, rows, gap):
    # Horizontal morphology is row-local. Process the six string bands once
    # per staff, keeping the page's x coordinates for notes at bar boundaries.
    top = max(0, int(rows[0] - gap))
    band = ink[top:round(rows[-1] + gap) + 1]
    kernel = np.ones((1, max(12, round(gap * 3))), np.uint8)
    horizontal = cv2.morphologyEx(band, cv2.MORPH_OPEN, kernel)
    return top, cv2.subtract(band, horizontal)


def split_fret_columns(group, ink, rows, gap):
    """Separate adjacent multi-digit frets only at two real rhythm stems."""
    if len(group) < 2 or not all(g['char'].isdigit() for g in group):
        return [group]
    # In runs of sixteenths/32nds, neighbouring digits can be closer
    # together than the OCR word gap. Each must own a distinct long stem.
    def stem(x):
        a = max(0,round(x-gap*.14))
        zone = ink[round(rows[-1]+gap*.78):round(rows[-1]+gap*2.14),a:round(x+gap*.14)+1]
        return bool(zone.size and zone.mean(axis=0).max() > .91)
    points = [g['x']+g['w']/2 for g in group]
    if all(z-x > gap*.62 for x,z in zip(points,points[1:])):
        supported = [stem(x) for x in points]
        if all(supported):
            return [[g] for g in group]
        # A small leading or trailing unstemmed digit is a separate
        # candidate. It still needs a real main note before becoming grace.
        if (len(group)==2 and sum(supported)==1 and 'h' in group[0] and 'h' in group[1]
                and (group[supported.index(False)]['h'] < group[supported.index(True)]['h']*.92
                     or (supported[1] and group[0]['char']=='0' and group[0]['h'] < group[1]['h']))
                and all(g['score'] > .70 for g in group)):
            return [[g] for g in group]
    if len(group) not in (3,4):
        return [group]
    candidates = []
    for split in range(1,len(group)):
        parts = (group[:split], group[split:])
        if not all(len(p)<=2 and int(''.join(g['char'] for g in p))<=24 for p in parts):
            continue
        centres = [(p[0]['x']+p[-1]['x']+p[-1]['w'])/2 for p in parts]
        if centres[1]-centres[0] < gap*1.12 or not all(rhythm_at(ink,x,rows,gap) for x in centres):
            continue
        candidates.append(parts)
    return candidates[0] if len(candidates)==1 else [group]


def line_notes(ink, rows, gap, left, right, staff_band=None, joint=False):
    origin, cleaned = staff_band if staff_band is not None else staff_without_lines(ink, rows, gap)
    notes, unknown, unresolved = [], [], []
    for string, row in enumerate(rows, 1):
        top, bottom = max(0, round(row - gap * .47)), min(ink.shape[0], round(row + gap * .48))
        band = cleaned[top-origin:bottom-origin, left:right]
        _, labels, stats, _ = cv2.connectedComponentsWithStats(band, 8)
        glyphs, components, diagonals = [], [], []
        for label, (x, y, w, h, area) in enumerate(stats[1:], 1):
            if h < gap * .38 or h > gap * 1.05 or w < max(1, gap * .04) or w > gap * 1.4 or area < gap * gap * .012: continue
            mask = (labels[y:y + h, x:x + w] == label).astype(np.uint8)
            if clipped_stem_fragment(mask, ink, x+left, y+top, row, gap, bottom):
                # Keep a wide, ambiguous intersection locatable even when
                # the continuing stem rules it out as a separate attack.
                if w >= 1.6*h:
                    char, score, _ = read_glyph(mask)
                    if char.isdigit() and score < .63:
                        detail = f'第 {string} 弦符干与弦线重叠，请核对疑似数字 {char}'
                        unknown.append(detail)
                        unresolved.append(dict(raw=char,string=string,category='stem',detail=detail,
                                               bbox=[left+x,top+y,left+x+w,top+y+h]))
                continue
            # A circled chord has a stroke that passes out of both sides
            # of the string crop. A true digit stays inside the band.
            if (string==1 and w < .5*gap and h >= .87*gap and y <= 1 and
                    top > gap and np.all(ink[top-round(.22*gap):top, max(0,x+left-3):x+left+w+3].any(axis=1))
                    and np.all(ink[bottom:bottom+round(.23*gap), max(0,x+left-3):x+left+w+3].any(axis=1))):
                continue
            components.append((label, x, y, w, h))
            direction = slide_direction(mask, row-(top+y), gap)
            if direction:
                diagonals.append((left+x, left+x+w, direction))
            if w < gap * .2 or area < gap * gap * .025: continue
            char, score, margin = read_glyph(mask)
            # A tie may be part of the same connected component as a fret or
            # harmonic touch digit. Its long thin tail is not another digit.
            if score < .67 or char in '<>()':
                separated = separate_digit_curve(mask, gap)
                if not separated:
                    separated = separate_digit_staff(mask, gap, row-(top+y))
                if separated:
                    start, w, (char, score, margin) = separated
                    x += start
            is_one = char == '1' and abs(top + y + h / 2 - row) < gap * .12 and h < gap * .85 and score > .72
            if char not in '<>()' and not is_one and (h < gap * .55 or w < gap * .28 or w / h < .3): continue
            if char in '<>()' and (score < .67 or margin < .015): continue
            glyphs.append({'x': x + left, 'y': y + top, 'w': w, 'h': h, 'char': char, 'score': score, 'margin': margin})
        parenthesized = parenthesis_words(components, labels, gap, left, top, string, joint)
        glyphs = [g for g in glyphs if not any(p['bbox'][0] <= g['x'] + g['w'] / 2 <= p['bbox'][2] for p in parenthesized)]
        for note in parenthesized:
            detail = f"第 {string} 弦括号音 {note['raw']} 请核对；延音可填写 ~"
            notes.append(note); unknown.append(detail)
            unresolved.append({'raw': note['raw'], 'bbox': note['bbox'], 'string': string, 'detail': detail, 'category': 'link'})
        glyphs.sort(key=lambda g: g['x'])
        for start, end, direction in diagonals:
            before = next((g for g in reversed(glyphs) if g['x']+g['w'] <= start), None)
            after = next((g for g in glyphs if g['x'] >= end), None)
            held = next((p for p in parenthesized if 0 <= start-p['bbox'][2] < gap*.45), None)
            if (held and after and after['char'].isdigit() and after['x']-end < gap*.45
                    and (int(after['char'])-held['fret'])*direction > 0):
                held['slide'] = True
                glyphs = [g for g in glyphs if not start <= g['x']+g['w']/2 < end]
                continue
            if after and after['char'].isdigit() and after['x']-end < gap*.45 and (not before or start-before['x']>gap*2) and (joint or rhythm_at(ink,after['x']+after['w']/2,rows,gap)):
                glyphs = [g for g in glyphs if not start <= g['x']+g['w']/2 < end]
                continue
            if not before or not after or not all(g['char'].isdigit() and g['score'] >= .72 for g in (before,after)): continue
            if max(start-before['x']-before['w'], after['x']-end) > gap*.65: continue
            x, z = before['x']+before['w']/2, after['x']+after['w']/2
            if (int(after['char'])-int(before['char']))*direction <= 0: continue
            if not grace_slur(ink, x, z, row, gap, diagonal=True) and not (
                    .95*gap < z-x < 2.65*gap and rhythm_at(ink,z,rows,gap)
                    and (rhythm_at(ink,x,rows,gap) or before['h'] < after['h']*.94)):
                continue
            glyphs = [g for g in glyphs if not start <= g['x']+g['w']/2 < end]
            before['slide'] = True
            if before['h'] < after['h']*.94 and not rhythm_at(ink,x,rows,gap):
                before['startsFret'] = True
            after['startsFret'] = True
        groups = []
        for glyph in glyphs:
            if not groups or glyph.get('startsFret') or glyph['x'] - (groups[-1][-1]['x'] + groups[-1][-1]['w']) > gap * .6: groups.append([glyph])
            else: groups[-1].append(glyph)
        for group in (part for g in split_harmonic_groups(groups) for part in split_fret_columns(g,ink,rows,gap)):
            text = ''.join(g['char'] for g in group)
            box = [group[0]['x'], min(g['y'] for g in group), group[-1]['x'] + group[-1]['w'], max(g['y'] + g['h'] for g in group)]
            base = {'string': string, 'x': (box[0] + box[2]) / 2, 'bbox': box, 'raw': text}
            if group[-1].get('slide'): base['slide'] = True
            match = re.fullmatch(r'(\d{1,2})<([\d.]+)>', text)
            natural = re.fullmatch(r'<([\d.]+)>', text)
            if match and int(match[1]) <= 24:
                base.update(fret=int(match[1]), harmonic={'type': 'artificial', 'touch': float(match[2]) - int(match[1])})
                base['x'] = (group[0]['x'] + group[0]['x'] + group[0]['w']) / 2
            elif natural: base.update(fret=round(float(natural[1])), harmonic={'type': 'natural', 'touch': float(natural[1])})
            elif re.fullmatch(r'\d{1,2}', text) and int(text) <= 24: base['fret'] = int(text)
            elif text == 'x': base.update(fret=0, dead=True)
            elif re.fullmatch(r'\(\d{1,2}\)', text) and int(text[1:-1]) <= 24:
                base.update(fret=int(text[1:-1]), parenthesized=True,
                            linkEvidence=evidence('inferred', '括号音的延音或弱奏含义需核对', text))
                detail = f'第 {string} 弦括号音 {text} 请核对；延音可填写 ~'
                unknown.append(detail)
                unresolved.append({'raw': text, 'string': string, 'bbox': box, 'detail': detail, 'category': 'link'})
            else:
                detail = f'第 {string} 弦数字需核对（{text}），已保留位置'
                unknown.append(detail)
                unresolved.append({'raw': text, 'string': string, 'bbox': box, 'detail': detail})
                continue
            if base['fret'] > 24 or (base.get('harmonic') and not 2.4 <= base['harmonic']['touch'] <= 24):
                detail = f'第 {string} 弦泛音 {text} 品位或触点需核对'
                unknown.append(detail)
                unresolved.append({'raw': text, 'string': string, 'bbox': box, 'detail': detail})
                continue
            if any(g['score'] < .63 or g['margin'] < .025 for g in group):
                detail = f'第 {string} 弦数字 {text} 清晰度不足'
                unknown.append(detail)
                unresolved.append({'raw': text, 'string': string, 'bbox': box, 'detail': detail})
                # Long string/stem intersections and arcs can match a digit
                # after template normalization has discarded its proportions.
                # Keep the mark in the editor without sounding a guessed fret.
                if len(group) == 1 and text.isdigit() and group[0]['w'] >= 1.6 * group[0]['h']:
                    continue
            notes.append(base)
    return sorted(notes, key=lambda n: n['x']), unknown, unresolved


def rhythm_at(ink, x, rows, gap):
    bottom = rows[-1]
    low, high = round(bottom + gap * .55), min(ink.shape[0], round(bottom + gap * 4.5))
    a, b = max(0, round(x - gap * .36)), min(ink.shape[1], round(x + gap * .36) + 1)
    section = ink[low:high, a:b]
    if not section.size: return None
    stem = a + int(section.sum(axis=0).argmax())
    column = ink[low:high, stem]
    ys = np.where(column)[0]
    if len(ys) < gap * .55: return None
    # A separate percussion asterisk can sit directly under the stem. The
    # end of the continuous vertical stroke anchors the beam search window.
    runs = np.split(ys, np.flatnonzero(np.diff(ys) > 2) + 1)
    stroke = max(runs, key=len)
    if len(stroke) < gap * .55: return None
    end = low + int(stroke[-1])
    # Each beam must extend beyond the stem by a visible horizontal run.
    beam_rows = []
    for y in range(max(low, round(end - gap * 1.5)), min(high, end + 2)):
        before = ink[y, max(0, stem - round(gap * .7)):max(0, stem - 2)]
        after = ink[y, min(ink.shape[1], stem + 2):min(ink.shape[1], stem + round(gap * .7))]
        if (before.size and before.mean() > .72) or (after.size and after.mean() > .72): beam_rows.append(y)
    clusters = []
    for y in beam_rows:
        if not clusters or y - clusters[-1][-1] > 2: clusters.append([y])
        else: clusters[-1].append(y)
    beams = len(clusters)
    if beams > 4: return None
    from tab_marks import free_flags
    if beams < 2 and len(stroke) > gap*1.65:
        beams = max(beams,free_flags(ink, bottom, stem, gap))
    dots = dot_count(ink, stem, low, high, gap, right=.95)
    # Isolated short stem below the staff, including dotted half notes.
    # A normal downstem reaches the TAB and cannot pass the blank-lane check.
    start = low+int(stroke[0])
    if (not beams and 1.28*gap < start-bottom < 1.7*gap and 2.25*gap < end-bottom < 2.75*gap
            and not ink[low:start-1,max(0,stem-1):stem+2].any()):
        return {'denominator': 2, 'duration': 2*(2-2.0**(-dots)), 'dotted': dots>0, 'dots': dots}
    return {'denominator': 4 * 2 ** beams, 'duration': (1 / 2 ** beams) * (2 - 2.0 ** (-dots)), 'dotted': dots > 0, 'dots': dots}


def has_tab_header(ink, rows, gap, left):
    # TAB clefs/time signatures cross several inter-string gaps. A fret
    # printed early on a plain TAB line does not, and must not be cropped.
    density = []
    for a, b in zip(rows, rows[1:]):
        y = (a + b) / 2
        cut = ink[max(0, round(y - gap * .15)):round(y + gap * .15), max(0, round(left + gap * .6)):round(left + gap * 3.3)]
        density.append(float(cut.mean()) if cut.size else 0)
    return sum(d > .075 for d in density) >= 3


def grace_slur(ink, origin, target, row, gap, diagonal=False):
    """Check the arch connecting a small, stemless fret to its main note."""
    left, right = round(origin), round(target)+1
    top, bottom = round(row-gap*1.55), round(row-gap*.55)
    if not gap*.8 <= right-left <= gap*2 or top < 0 or bottom > ink.shape[0]: return False
    band = ink[top:bottom, left:right].copy()
    # Exclude the neighboring string, which otherwise looks like a flat slur.
    band[round(row-gap-gap*.07)-top:round(row-gap+gap*.07)-top+1] = 0
    w = band.shape[1]
    def height(start, end):
        yy, xx = np.where(band[:,round(w*start):round(w*end)])
        if len(set(xx)) < (1 if diagonal else max(2, round(w*.09))): return None
        return np.quantile(yy, .9)
    a, crown, z = height(0,.23), height(.32,.68), height(.77,1)
    return (None not in (a,crown,z) and min(a-crown,z-crown) >= gap*.23
            and abs(a-z) < gap*.22 and crown < gap*.42)


def recognize_system_at_scale(page, staff, measures, scale, render_cache=None):
    cache = render_cache if render_cache is not None else {}
    if scale not in cache:
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
        cache[scale] = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    gray = cache[scale]
    from printed_rhythm import page_ink
    ink = page_ink(page, scale, cache)
    rows, gap = [y * scale for y in staff['ys']], staff['gap'] * scale
    staff_band = staff_without_lines(ink, rows, gap)
    from joint import standard_staff, joint_events
    x0, x1 = round(staff['boundaries'][0]*scale), round(staff['boundaries'][-1]*scale)
    standard = standard_staff((gray < 230).astype(np.uint8), rows, gap, x0, x1)
    if standard:
        # Five surviving lines of the preceding TAB are not a companion
        # staff. Several hanging stems aligned under this TAB rule that out.
        zone = ink[round(rows[-1]+gap*.68):round(rows[-1]+gap*2.32), x0:x1]
        if zone.size:
            columns = np.flatnonzero(zone.mean(axis=0) > .88)
            if len(columns) and 1 + np.count_nonzero(np.diff(columns) > gap*.35) >= 4:
                standard = None
    if standard:
        # Keep antialiasing for the thin five-line staff, but avoid closing
        # the counters in small TAB digits (3/8, 5/6).
        staff_band = staff_without_lines((gray < 116).astype(np.uint8), rows, gap)
    for arrow in staff.get('arrows', []):
        staff_band[1][:, max(0, round(arrow*scale-gap*.33)):round(arrow*scale+gap*.33)] = 0
    results = []
    for measure in measures:
        left, right = round(measure['bbox'][0] * scale + gap * .6), round(measure['bbox'][2] * scale - gap * .35)
        tab_header = not results and measure['bbox'][0] <= staff['boundaries'][0] + staff['gap'] and has_tab_header(ink, rows, gap, staff['boundaries'][0] * scale)
        if tab_header:
            left += round(gap * (3.3 if measure['staff'] == 0 and page.number == 0 else 1.6))
        tokens, issues, unresolved = line_notes(ink, rows, gap, max(0, left), min(gray.shape[1], right), staff_band, bool(standard))
        if standard:
            # A thick antialiased 5 can look like a 6 at a single threshold.
            # Check the open lower-left edge and re-read the same digit at
            # higher and lower contrast before changing the fret.
            for token in tokens:
                if token['raw'] != '6':
                    continue
                a,b,c,d = token['bbox']
                glyph = gray[b:d,a:c]
                if (glyph[round((d-b)*.54):round((d-b)*.82),:max(1,(c-a)//3)] < 116).any(axis=1).all():
                    continue
                votes = [read_glyph(glyph < level) for level in (84, 132, 155)]
                if all(char == '5' and score >= .69 for char,score,_ in votes):
                    token.update(raw='5', fret=5)
        else:
            from stem_frets import stem_frets
            tokens = stem_frets(ink, rows, gap, left, right, tokens, unresolved, read_glyph)
            for token in tokens:
                if token['raw'] not in ('6','(6)') or gap < 12:
                    continue
                # An antialiased 5 may score as 6 after resizing. Its bowl
                # opens on the left, with ink both above and below that gap.
                x, y = round(token['x']), rows[token['string']-1]
                cut = ink[round(y-.44*gap):round(y+.44*gap),x-round(.26*gap):x+round(.26*gap)+1]
                if not cut.size:
                    continue
                edge = cut[:,:round(cut.shape[1]*.40)].any(axis=1)
                a,b = round(.54*len(edge)),round(.76*len(edge))
                if (np.count_nonzero(~edge[a:b]) >= max(2,gap*.08) and edge[a-2:a].all()
                        and edge[b:].sum() >= 2 and cut[:round(len(edge)*.22)].sum(axis=1).max() > gap*.34):
                    token.update(raw=token['raw'].replace('6','5'),fret=5)
        groups = []
        for token in tokens:
            if not groups or token['x'] - groups[-1][0]['x'] > gap * .6: groups.append([token])
            else: groups[-1].append(token)
        events = []
        if standard:
            # A sweep arrow has a continuous shaft crossing the strings.
            # Its triangular tip alone can look like an extra muted stroke.
            for group, following in zip(groups[:], groups[1:]):
                note = group[0]
                if (len(group) == 1 and len(following) >= 2
                        and all(n.get('dead') for n in following)
                        and .65*gap < following[0]['x']-note['x'] < 1.35*gap):
                    x, y = round(note['x']), rows[note['string']-1]
                    shaft = ink[round(y-1.75*gap):round(y-.35*gap),max(0,x-2):x+3]
                    if shaft.size and shaft.mean(axis=0).max() > .92:
                        groups.remove(group)
            # The companion treble clef reaches farther right than the TAB
            # letters. Its clipped lower hook can resemble a quarter rest.
            music_left = max(left, round(x0+standard[1]*3.65)) if tab_header else left
            event_voices, joint_issues = joint_events(ink, standard, groups, music_left, right, unresolved)
            issues.extend(joint_issues)
        else:
            from tab_marks import arpeggio_columns, circled_chord, read_techniques, half_rest
            arpeggio_columns(ink, rows, gap, groups)
            events = [r for r in rest_events(ink, rows, gap, left, right)
                      if not any(n.get('parenthesized') and n['bbox'][0] <= r['x'] <= n['bbox'][2]+gap*.1
                                 and abs(rows[n['string']-1]-r['y']) < gap*.8 for n in tokens)]
            # The lower flag of a sixteenth rest can look like a 7.
            # Only the full rest glyph can remove an unstemmed fragment.
            groups = [group for group in groups if not (
                {(t['string'],t['raw']) for t in group} in ({(4,'7')}, {(3,'4'),(4,'7')})
                and any(r['denominator']==16 and r['score']>.79 and abs(r['x']-group[0]['x']) < .3*gap
                        and abs(r['y']-(rows[2]+rows[3])/2)<.22*gap for r in events)
                and not rhythm_at(ink,group[0]['x'],rows,gap))]
            # A dotted quarter rest's central stroke can be split out as
            # a 1. A separate stem below the staff rules this repair out.
            def rest_fragment(group):
                if len(group)!=1 or group[0]['string']!=3 or group[0]['raw']!='1':
                    return False
                x = group[0]['x']
                if not any(r['denominator']==4 and r['dotted'] and r['score']>.85
                           and abs(r['x']-x)<.18*gap for r in events):
                    return False
                lane = ink[round(rows[-1]+.75*gap):round(rows[-1]+2.3*gap),round(x-.18*gap):round(x+.18*gap)]
                return lane.size and lane.mean(axis=0).max()<.25
            groups = [g for g in groups if not rest_fragment(g)]
            normal_height = float(np.median([n['bbox'][3] - n['bbox'][1] for n in tokens])) if tokens else 0
            for group_index, group in enumerate(groups):
                x = sum(n['x'] for n in group) / len(group)
                rhythm = rhythm_at(ink, x, rows, gap)
                if (rhythm and rhythm['denominator']==4 and len(group)==1 and group[0].get('slide')
                        and group[0]['bbox'][3]-group[0]['bbox'][1] < normal_height*.93):
                    # Small fingering numbers below the strings can look
                    # like short stems. A full downstem must reach the beam lane.
                    lane = ink[round(rows[-1]+gap*.74):round(rows[-1]+gap*2.28),round(x-gap*.19):round(x+gap*.19)+1]
                    if lane.size and lane.mean(axis=0).max() < .62: rhythm = None
                if not rhythm and len(groups)==1 and len(group)>=2:
                    rhythm = circled_chord(ink, rows, gap, group, read_glyph)
                    if rhythm:
                        cleared = [u for u in unresolved if any(u.get('string')==n['string']
                                   and u['bbox'][0] <= x <= u['bbox'][2] for n in group)]
                        issues = [s for s in issues if not any(s==u['detail'] for u in cleared)]
                        unresolved = [u for u in unresolved if u not in cleared]
                if not rhythm:
                    following = groups[group_index + 1] if group_index + 1 < len(groups) else []
                    grace = (normal_height > 0 and all(n['bbox'][3] - n['bbox'][1] <= normal_height * (.92 if n.get('slide') else .83) for n in group)
                             and all(any(next_note['string'] == n['string'] and 0 < next_note['x'] - n['x'] <= gap * 2 for next_note in following) for n in group))
                    if not grace and len(group) == 1:
                        note = group[0]
                        target = next((n for n in following if n['string'] == note['string']), None)
                        height = note['bbox'][3] - note['bbox'][1]
                        if (target and height <= normal_height*.92 and height < target['bbox'][3]-target['bbox'][1]
                                and rhythm_at(ink, target['x'], rows, gap)):
                            grace = note.get('slide') or grace_slur(ink, x, target['x'], rows[note['string']-1], gap)
                    if not grace: issues.append('符干/符梁不清晰，请核对时值')
                    rhythm = {'denominator': 16 if grace else 4, 'duration': 0, 'dotted': False, **({'grace': True} if grace else {})}
                if group[0].pop('arpeggioMark',False):
                    rhythm.update(stroke='down', arpeggio=True)
                events.append({'x': x, 'notes': group, **rhythm})
            from continuations import continuation_events
            events.extend(continuation_events(ink, rows, gap, left, right, events, rhythm_at, unresolved))
            from stem_frets import read_triplet_brackets
            read_triplet_brackets(ink, rows[-1], gap, left, right, events, read_glyph)
            expected = measure['meter'][0]*4/measure['meter'][1]
            if abs(sum(e['duration'] for e in events)+2-expected) < .001:
                rest = half_rest(ink, rows, gap, left, right, events)
                if rest:
                    events.append(rest)
            from tab_recovery import body_hits
            body_hits(ink,rows,gap,left,right,events,measure['meter'])
            from tab_recovery import recover_timed_symbols
            recover_timed_symbols(ink,rows,gap,left,right,events,unresolved,expected,rhythm_at,read_glyph)
            read_techniques(ink, rows, gap, left, right, events, read_glyph)
            if all(e['duration'] or e.get('grace') for e in events):
                issues = [s for s in issues if '符干/符梁不清晰' not in s]
            event_voices = [events]
        voices=[]
        for events in event_voices:
            beats, offset = [], 0
            for event in sorted(events, key=lambda e: e['x']):
                group = event['notes']
                x = event['x']
                rhythm = {k: event[k] for k in ('denominator','duration','dotted','dots','grace','tuplet','stroke','arpeggio','tapping','percussion') if k in event}
                notes=[{k: ([v / scale for v in value] if k=='bbox' else value) for k,value in n.items() if k!='x'} for n in group]
                beats.append({'offset': offset, **rhythm, 'notes': notes, 'x': x / scale, 'hammerToNext': event.get('hammerToNext',False),
                              'rhythmEvidence': evidence('inferred' if rhythm['duration'] > 0 or rhythm.get('grace') else 'missing', '小号音符与紧邻同弦主音形成的装饰音草稿' if rhythm.get('grace') else '五线谱图形对应的时值草稿' if standard else '六线谱节奏图形形成的草稿')})
                offset += rhythm['duration']
            voices.append(beats)
        expected = measure['meter'][0] * 4 / measure['meter'][1]
        for index, beats in enumerate(voices):
            total=sum(b['duration'] for b in beats)
            if abs(total - expected) > .001: issues.append(f'声部 {index+1} 时值合计 {total:g} 拍，应为 {expected:g} 拍；检查附点、休止和连音')
        if not voices[0]: issues.append('未识别到音符，请手动校正或使用模型识谱')
        updated = {**measure, 'beats': voices[0], 'voices': voices[1:], 'rhythmSource': 'joint' if standard else 'tab',
                   'staffGeometry': {'lines': staff['ys'], 'left': staff['boundaries'][0], 'right': staff['boundaries'][-1]},
                   'unresolved': [{**u, 'bbox': [v / scale for v in u['bbox']]} for u in unresolved],
                   'issues': list(dict.fromkeys(['图片识谱草稿，请对照原谱核对后确认', *issues])), 'status': 'review', 'confirmed': False, 'source': 'optical'}
        updated['evidence'] = measure_evidence(updated, 'optical')
        updated.pop('rhythmRecovery', None)  # Previous recovery evidence belongs to the previous notes.
        updated.pop('shortEnding', None)
        # A clef/time-signature stroke can be mistaken for a barline, leaving
        # a tiny TAB-only prefix. Never remove a region with musical evidence.
        if tab_header and measure['bbox'][2] - measure['bbox'][0] < staff['gap'] * 4 and not any(voices) and not unresolved:
            updated['_headerOnly'] = True
        results.append(updated)
    return results


def recognize_system(page, staff, measures, render_cache=None, multiscale=True):
    cache = render_cache if render_cache is not None else {}
    base = min(3, 3000 / page.rect.width, (16_000_000 / (page.rect.width * page.rect.height)) ** .5)
    native = None
    for image in page.get_image_info():
        box = image['bbox']
        if (box[0] <= staff['boundaries'][0] + staff['gap'] and box[2] >= staff['boundaries'][-1] - staff['gap']
                and box[1] <= staff['ys'][0] and box[3] >= staff['ys'][-1]):
            density = min(image['width'] / (box[2] - box[0]), image['height'] / (box[3] - box[1]))
            if density < 2: native = density
    if native is not None: base = min(base, native)
    results = recognize_system_at_scale(page, staff, measures, base, cache)
    if not multiscale:
        return results
    scales = [base]
    for factor in ((1.5, 2.25) if native is not None else (2 / 3, 4 / 3)):
        scale = min(base * factor, 4000 / page.rect.width, (16_000_000 / (page.rect.width * page.rect.height)) ** .5)
        if all(abs(scale - old) > .05 for old in scales): scales.append(scale)
    variants = [results] + [recognize_system_at_scale(page, staff, measures, scale, cache) for scale in scales[1:]]
    from multiscale import reconcile
    selected = [reconcile([variant[i] for variant in variants], scales, preserve_primary=native is not None)
                for i in range(len(results))]
    if native is None:
        from printed_rhythm import page_ink
        from performance_marks import check_system
        check_system(selected, variants, cache[base], page_ink(page, base, cache), staff, base, read_glyph)
    return selected
